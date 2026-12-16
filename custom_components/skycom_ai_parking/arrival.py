"""Session-bound local evidence, bounded arrival notifications and optional cloud fallback."""
import asyncio
import time
from io import BytesIO
from .capture import candidates, frame as evidence_frame, plate_quality, cloud_crop
from .core import consensus, normalize
from .vision import RemoteVision
from .cloud import recognize, debug_write
from .ai_config import profile
from .split_ai import resolve_split
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

class ArrivalMixin:
    def ai_config(self):
        return profile(self.hub.cfg,getattr(self,"cfg",{}).get("ai_override"))

    def arrival_busy(self):
        return bool(self.arrival_context and self.arrival_context["busy"])

    def arrival_payload(self,row,ctx):
        return {"space_id":self.id,"session_id":ctx["sid"],
                "notification_tag":"skycom-parking-"+ctx["sid"],"plate":row.get("plate"),
                "source":row.get("source"),"arrival_at":row["arrival"],
                "confirmed_at":row.get("confirmed_at"),"identified_at":row.get("identified_at"),
                "capture_at":ctx["capture_at"],"photo_at":row.get("arrival_photo_at"),
                "photo_url":("/api/skycom_ai_parking/session/"+ctx["sid"]+"/arrival") if row.get("arrival_photo") else None,
                "emitted_at":time.time()}

    async def session_row(self,sid):
        rows=await self.hub.run(self.hub.store.rows,"SELECT * FROM sessions WHERE id=? AND space=?",(sid,self.id))
        return rows[0] if rows else None

    async def active(self,sid,epoch=None):
        if getattr(self.hub,'maintenance_pause',False) or not self.enabled or self.stopping or (epoch is not None and epoch!=self.capture_epoch): return False
        row=await self.hub.run(self.hub.store.current,self.id)
        return bool(row and row["id"]==sid and (epoch is None or epoch==self.capture_epoch))

    async def publish_ready(self,ctx):
        async with self.publish_lock:
            if self.arrival_context is not ctx or ctx["ready"] or self.stopping or not self.enabled or getattr(self.hub,"maintenance_pause",False):return
            row=await self.session_row(ctx["sid"])
            if not row:return
            ctx["ready"]=True;ctx["sent_plate"]=row.get("plate")
            self.hub.hass.bus.async_fire("skycom_ai_parking_arrival_ready",self.arrival_payload(row,ctx))

    async def publish_plate(self,sid):
        async with self.publish_lock:
            ctx=self.arrival_context
            if not ctx or ctx["sid"]!=sid or not ctx["ready"] or not await self.active(sid):return
            row=await self.session_row(sid)
            if not row or not row["plate"] or row["plate"]==ctx["sent_plate"]:return
            ctx["sent_plate"]=row["plate"]
            self.hub.hass.bus.async_fire("skycom_ai_parking_plate_identified",self.arrival_payload(row,ctx))

    async def ready_deadline(self,ctx):
        await asyncio.sleep(max(0,ctx["confirmed"]+15-time.time()))
        await self.publish_ready(ctx)

    async def apply_identification(self,sid,plate,confidence,source,best,epoch=None):
        hub=self.hub
        if not await self.active(sid,epoch):return False
        row=await self.session_row(sid)
        if not row or row.get("source")=="manual":return False
        values={"plate":plate,"confidence":confidence,"source":source,"identified_at":time.time()}
        known=await hub.run(hub.store.rows,"SELECT * FROM vehicles WHERE plate=?",(plate,))
        if known:
            values.update({k:known[0][k] for k in ("make","model","color") if known[0][k]})
        name=None
        # Commit plate and selected photo together so notification payloads cannot
        # observe a new plate paired with the old generic image.
        # Do not silently substitute a photo taken minutes into a visit.
        in_arrival_window=best and row.get("confirmed_at") and row["arrival"]-10<=best.at<=row["confirmed_at"]+15
        if hub.cfg["photos"] and in_arrival_window and not row.get("identified_at"):
            name=await hub.run(hub.write_photo,best.jpeg)
            values.update(arrival_photo=name,arrival_photo_at=best.at)
        if not await self.active(sid,epoch):
            if name:await hub.run(hub.remove_photos,[name])
            return False
        saved=await hub.run(hub.store.identify_current,self.id,sid,values)
        if name:
            if saved and row.get("arrival_photo"):
                await hub.run(hub.remove_photos,[row["arrival_photo"]])
            elif not saved:
                await hub.run(hub.remove_photos,[name])
        if not saved:return False
        self.current=await hub.run(hub.store.current,self.id)
        self.notify()
        await self.publish_plate(sid)
        return True

    async def collect_stream(self,ctx,end):
        hub=self.hub
        stream=self.cfg.get("capture_stream")
        if ctx["epoch"]!=self.capture_epoch or not stream or ctx["capture_source"]!="rtsp" or not isinstance(hub.vision,RemoteVision):
            return []
        try:
            data=await hub.run(hub.vision.capture_frames,stream,ctx["lower"],end,24,
                self.cfg.get("ocr_roi") or self.cfg["roi"],self.cfg.get("masks",[]))
            return [await hub.run(evidence_frame,t,jpeg) for t,jpeg in data]
        except Exception:
            self.capture_error="RTSP history unavailable"
            return []

    async def arrival_pipeline(self,ctx,initial):
        sid=ctx["sid"]
        try:
            batch=initial+await self.collect_stream(ctx,ctx["capture_at"])
            first=candidates(batch,ctx["lower"],ctx["confirmed"]+15,6)
            readings=[]
            seen=set();details={}
            await self.read_batch(sid,first,readings,seen,details,ctx["epoch"])
            value,confidence=consensus([v for _,v in readings])
            if not value and await self.active(sid,ctx["epoch"]):
                # Allow post-arrival frames while acquisition continues.
                await asyncio.sleep(max(0,ctx["confirmed"]+10-time.time()))
                if not await self.active(sid,ctx["epoch"]):return
                end=min(time.time(),ctx["confirmed"]+15)
                batch+=self.evidence.between(ctx["lower"],end)+await self.collect_stream(ctx,end)
                remaining=candidates([f for f in batch if f.digest not in seen and all(abs(f.at-old.at)>=.25 for old,_ in readings)],ctx["lower"],end,max(0,10-len(seen)))
                await self.read_batch(sid,remaining,readings,seen,details,ctx["epoch"])
            vehicle_frames=ctx.pop("vehicle_frames",[])+list(self.frames)
            await self.resolve_batch(sid,batch,readings,details,"arrival",ctx["expected"],ctx["epoch"],vehicle_frames=vehicle_frames)
        except Exception:
            if await self.active(sid,ctx["epoch"]):self.error="Arrival identification unavailable"
        finally:
            ctx.pop("vehicle_frames",None)
            ctx["busy"]=False
            await self.publish_ready(ctx)
            self.notify()

    async def read_batch(self,sid,batch,readings,seen,details,epoch):
        from PIL import Image
        hub=self.hub
        if self.ai_config()["mode"]=="cloud" and self.ai_config().get("ai_strategy")!="split":return
        for f in batch:
            if not await self.active(sid,epoch) or len(seen)>=10:return
            if f.digest in seen or any(abs(f.at-old.at)<.25 for old,_ in readings):continue
            seen.add(f.digest)
            def read():
                with Image.open(BytesIO(f.jpeg)) as img:
                    return hub.vision.read_plate_details(img.convert("RGB"))
            try:
                async with hub.vision_lock:
                    result=await hub.run(read)
                details[f.digest]=result
                readings.append((f,(result.get("plate"),result.get("confidence"))))
                await debug_write(hub.store,hub.run,"debug_add",self.id,sid,"ocr",{"capture_at":f.at,"plate":result.get("plate"),"confidence":result.get("confidence"),"bbox":result.get("bbox"),"ambiguous":result.get("ambiguous"),"method":result.get("method","direct"),"zone":"ocr","status":"detected" if result.get("bbox") else "no_bbox"},f.jpeg)
            except Exception:
                self.error="Local OCR unavailable"
                await debug_write(hub.store,hub.run,"debug_add",self.id,sid,"ocr",{"capture_at":f.at,"status":"error","validation":"local_ocr_unavailable"},f.jpeg)

    async def identify_batch(self,sid,batch,reason,epoch,vehicle_frames=None):
        readings=[];details={}
        await self.read_batch(sid,batch,readings,set(),details,epoch)
        await self.resolve_batch(sid,batch,readings,details,reason,None,epoch,vehicle_frames=vehicle_frames)

    async def resolve_batch(self,sid,batch,readings,details,reason,expected,epoch,vehicle_frames=None):
        hub=self.hub
        cfg=self.ai_config()
        if not await self.active(sid,epoch):return
        plate,conf=consensus([v for _,v in readings])
        if expected and plate and expected!=plate: return
        if plate:
            matches=[(f,c) for f,(p,c) in readings if normalize(p)==plate and c is not None and c>=.90]
            ranked_matches=[(await hub.run(plate_quality,f,details.get(f.digest,{})),f) for f,c in matches]
            best=max(ranked_matches,key=lambda sf:sf[0])[1]
            if not await self.apply_identification(sid,plate,conf,"local",best,epoch):return
        # Conflicting strong local reads must not be resolved by guessing in cloud.
        strong={normalize(p) for _,(p,c) in readings if c is not None and c>=.90 and normalize(p)}
        if len(strong)>1:
            await debug_write(hub.store,hub.run,"debug_add",self.id,sid,"decision",{"role":"plate","status":"skipped","validation":"conflicting_local_reads"})
            return
        row=await self.session_row(sid)
        if not row:return
        if cfg.get("ai_strategy")=="split":
            await resolve_split(self,sid,batch,readings,details,reason,epoch,cfg,vehicle_frames=vehicle_frames)
            return
        known=await hub.run(hub.store.rows,"SELECT plate FROM vehicles WHERE plate=?",(row["plate"],)) if row["plate"] else []
        if cfg["mode"]=="local":
            await debug_write(hub.store,hub.run,"debug_add",self.id,sid,"decision",{"status":"skipped","validation":"local_mode"})
            return
        if not (reason=="manual" or cfg["mode"]=="cloud" or not row["plate"] or (cfg["mode"]=="enhanced" and not known)):return
        # Prefer actual OCR evidence over generic image quality. Never upsample an
        # uncertain string into a confirmed registration. Cloud uses masked OCR ROI.
        pool=[f for f in candidates(batch,min((f.at for f in batch),default=0),time.time(),10)
              if not details.get(f.digest,{}).get("ambiguous")]
        ranked=sorted([(await hub.run(plate_quality,f,details.get(f.digest,{})),f) for f in pool],
                      key=lambda sf:sf[0],reverse=True)
        ranked=[f for _,f in ranked]
        if not ranked:return
        async def call(f,why):
            # In enhanced mode keep vehicle context; otherwise prioritize plate crop.
            jpeg=await hub.run(cloud_crop,f,{} if cfg["mode"]=="enhanced" else details.get(f.digest,{}))
            async with hub.ai_lock:
                if not await self.active(sid,epoch) or cfg["mode"]=="local":return None
                return await recognize(async_get_clientsession(hub.hass),hub.store,hub.run,cfg,sid,self.id,dt_util.now().date().isoformat(),why,jpeg)
        first=await call(ranked[0],reason)
        if not first or not await self.active(sid,epoch):return
        candidate=normalize(first.pop("plate",None))
        first["source"]="local+cloud" if row["plate"] else "cloud"
        await hub.run(hub.store.identify_current,self.id,sid,first)
        second_frame=next((f for f in ranked[1:] if abs(f.at-ranked[0].at)>=.25),None)
        if not row["plate"] and candidate and second_frame and reason=="arrival" and (not strong or candidate in strong):
            await asyncio.sleep(15)
            current=await hub.run(hub.store.current,self.id)
            if current and current["id"]==sid and not current["plate"]:
                second=await call(second_frame,"retry")
                if second and normalize(second.get("plate"))==candidate:
                    await self.apply_identification(sid,candidate,None,"cloud_consensus",ranked[0],epoch)
        self.current=await hub.run(hub.store.current,self.id)
        self.notify()
