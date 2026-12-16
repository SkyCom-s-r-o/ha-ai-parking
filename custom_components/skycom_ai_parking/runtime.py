"""HA lifecycle adapter. A single worker owns each camera's local state."""
from __future__ import annotations
import asyncio
import logging
import hashlib
import time
import uuid
from collections import deque
from pathlib import Path
from homeassistant.components.camera import async_get_image
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from .const import DEFAULTS, DEFAULT_INFERENCE_URLS
from .core import Store, Machine, consensus, normalize
from .capture import Buffer, frame as evidence_frame, candidates
from .arrival import ArrivalMixin
from .vision import Vision, RemoteVision, local_runtime_available
from .cloud import recognize, debug_write
from .lifecycle import Lifecycle

_LOG=logging.getLogger(__name__)

class Hub:
    def __init__(self,hass,entry):
        self.hass,self.entry=hass,entry
        self.root=Path(hass.config.path(".storage","skycom_ai_parking"))
        self.store=None
        self.vision=Vision(self.root/"models")
        self.spaces={}
        self.workers={}
        self.listeners=[]
        self.ai_lock=asyncio.Lock()
        self.vision_lock=asyncio.Lock()
        self.cfg={**DEFAULTS,**entry.data,**entry.options}
        self.tasks=set()
        self.maintenance_pause=False
        self.mutation_lock=asyncio.Lock()
        self.lifecycle=Lifecycle(self)

    async def run(self,fn,*args):
        return await self.hass.async_add_executor_job(fn,*args)

    async def start(self):
        self.store=await self.run(Store,self.root/"parking.sqlite3")
        await self.run(self.store.debug_config,self.cfg["debug_enabled"],self.cfg["debug_hours"])
        # Native ML wheels are unavailable on HA OS (musl); use the inference add-on there.
        await self.configure_vision()

        
        await self.lifecycle.start()
        spaces=self.entry.options.get("spaces") or [{"id":self.entry.entry_id,"name":self.entry.data["name"],"camera":self.entry.data["camera"],"trigger":self.entry.data.get("trigger"),"roi":[[0,0],[1,0],[1,1],[0,1]],"masks":[],"enabled":False}]
        for cfg in spaces:
            worker=Worker(self,cfg)
            self.spaces[cfg["id"]]=worker
            worker.current=await self.run(self.store.current,cfg["id"])
            self.workers[cfg["id"]]=self.hass.async_create_background_task(worker.loop(),"AI Parking "+cfg["name"])
            if cfg.get("trigger"):
                self.listeners.append(async_track_state_change_event(self.hass,[cfg["trigger"]],worker.trigger))
        self.maintenance=self.hass.async_create_background_task(self.cleanup(),"AI Parking retention")

    async def configure_vision(self):
        url=self.cfg.get("inference_url")
        async with self.vision_lock:
            if url or not await self.run(local_runtime_available):
                self.vision=RemoteVision(self.root/"models",url or DEFAULT_INFERENCE_URLS,self.cfg.get("inference_token",""))
                _LOG.info("AI Parking uses a local inference service")
            else:
                self.vision=Vision(self.root/"models")

    async def quiesce(self):
        self.maintenance_pause=True
        async with self.mutation_lock:pass
        for w in self.spaces.values():
            w.capture_epoch+=1;w.wake.set()
        # Wait until observations finish and all queued recognition jobs drain.
        for w in self.spaces.values():
            async with w.sample_lock:pass
        await asyncio.gather(*list(self.tasks),return_exceptions=True)
        for w in self.spaces.values():
            w.evidence.clear();w.frames.clear();w.parked_ocr.clear();w.plates.clear();w.plate_samples.clear()
            await self.run(w.machine.observe,None,time.time())
            w.notify()
        await self.run(self.store.checkpoint)

    def resume_monitoring(self):
        self.maintenance_pause=False
        for w in self.spaces.values():
            w.boundary=time.time();w.last_fingerprint=None;w.wake.set()

    async def stop(self):
        await self.lifecycle.stop()
        for unsub in self.listeners: unsub()
        jobs=[*self.workers.values(),self.maintenance,*self.tasks]
        # Request a graceful stop: executor operations must finish before closing SQLite.
        for w in self.spaces.values():
            w.stopping=True; w.wake.set()
        self.maintenance.cancel()
        await asyncio.gather(*self.workers.values(),return_exceptions=True)
        await asyncio.gather(*list(self.tasks),return_exceptions=True)
        await asyncio.gather(*jobs,return_exceptions=True)
        await self.run(self.store.close)

    async def cleanup(self):
        while True:
            async with self.mutation_lock:
                if not self.maintenance_pause:
                    paths=await self.run(self.store.purge,time.time(),int(self.cfg["history_days"]),int(self.cfg["photo_days"]))
                    await self.run(self.remove_photos,paths)
                    await self.run(self.store.debug_purge)
            await asyncio.sleep(300)

    def remove_photos(self,paths):
        base=(self.root/"snapshots").resolve()
        for name in paths:
            path=(base/name).resolve()
            if path.parent==base: path.unlink(missing_ok=True)

    def write_photo(self,jpeg):
        directory=self.root/"snapshots"; directory.mkdir(parents=True,exist_ok=True)
        name=str(uuid.uuid4())+".jpg"
        (directory/name).write_bytes(jpeg)
        return name

    def spawn(self,coro):
        task=self.hass.async_create_background_task(coro,"AI Parking identification")
        self.tasks.add(task); task.add_done_callback(self.tasks.discard)

class Worker(ArrivalMixin):
    def __init__(self,hub,cfg):
        self.hub,self.cfg=hub,cfg
        self.id=cfg["id"]; self.name=cfg["name"]
        self.machine=Machine(hub.store,self.id,hub.cfg["arrival_seconds"],hub.cfg["departure_seconds"])
        self.enabled=cfg.get("enabled",True); self.stopping=False
        self.wake=asyncio.Event(); self.listeners=set()
        self.current=None; self.available=False; self.error=None
        self.frames=deque(maxlen=5); self.parked_ocr=Buffer(max_bytes=12*1024*1024,max_frames=20); self.plates=deque(maxlen=4)
        self.evidence=Buffer()
        self.boundary=time.time()
        self.arrival_context=None
        self.publish_lock=asyncio.Lock()
        self.sample_lock=asyncio.Lock()
        self.capture_source="snapshot"
        self.capture_epoch=0
        self.capture_error=None
        self.last_frame_at=None
        self.last_positive_at=None
        self.plate_samples=deque(maxlen=4)
        self.latest=None; self.last_fingerprint=None; self.last_change=0
        self.last_ocr=0; self.last_positive=None
        self.empty_reference=None
        self.last_signature=None
        self.last_event=None
        self.metrics={}
        self.last_metrics=0

    def trigger(self,event):
        self.wake.set()

    def notify(self):
        for callback in list(self.listeners): callback()

    def status(self):
        return {"id":self.id,"name":self.name,"camera":self.cfg["camera"],"trigger":self.cfg.get("trigger"),
                "roi":self.cfg["roi"],"masks":self.cfg.get("masks",[]),"enabled":self.enabled,
                "status":self.machine.state,"available":self.available,"current":self.current,"error":self.error,
                "last_event":self.last_event,"ocr_roi":self.cfg.get("ocr_roi"),
                "capture_stream":self.cfg.get("capture_stream",""),"capture_source":self.capture_source,
                "capture_error":self.capture_error,"last_frame_at":self.last_frame_at,
                "buffer_frames":len(self.evidence.frames),"buffer_bytes":self.evidence.bytes,
                "ai_override":self.cfg.get("ai_override"),"effective_mode":self.ai_config()["mode"],
                "effective_strategy":self.ai_config().get("ai_strategy","legacy")}

    async def loop(self):
        while not self.stopping:
            failed=False
            try:
                if self.hub.maintenance_pause:
                    pass
                elif self.enabled:
                    async with self.sample_lock:
                        if not self.hub.maintenance_pause:await self.sample()
                else:
                    self.evidence.clear();self.frames.clear();self.parked_ocr.clear();self.plates.clear();self.plate_samples.clear()
                    self.boundary=time.time()
                    self.capture_epoch+=1
                    await self.hub.run(self.machine.observe,None,time.time())
                    self.notify()
            except Exception as exc:
                self.error=str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__
                failed=True
                self.evidence.clear();self.frames.clear();self.parked_ocr.clear();self.plates.clear();self.plate_samples.clear()
                self.boundary=time.time()
                self.capture_epoch+=1
                await self.hub.run(self.machine.observe,None,time.time())
                self.notify()
                _LOG.debug("Parking observation failed: %s",self.error)
            delay=2 if self.machine.state in ("arrival_pending","departure_pending") else (self.hub.cfg["occupied_interval"] if self.machine.state=="occupied" else self.hub.cfg["trigger_interval"] if self.cfg.get("trigger") else self.hub.cfg["empty_interval"])
            if self.capture_source=="rtsp": delay=min(delay,2)
            if failed or not self.available or not self.enabled or self.hub.maintenance_pause: delay=30
            try: await asyncio.wait_for(self.wake.wait(),delay)
            except TimeoutError: pass
            self.wake.clear()

    async def acquire(self):
        hub=self.hub
        stream=self.cfg.get("capture_stream")
        self.capture_error=None
        if stream and isinstance(hub.vision,RemoteVision):
            try:
                now=time.time()
                batch=await hub.run(hub.vision.capture_frames,stream,now-5,now,1,
                    [[0,0],[1,0],[1,1],[0,1]],self.cfg.get("masks",[]),False)
                if batch:
                    self.capture_source="rtsp"
                    return batch[-1]
                self.capture_error="No fresh RTSP frame; using HA snapshot"
            except Exception:
                self.capture_error="RTSP capture unavailable; using HA snapshot"
        elif stream:
            self.capture_error="RTSP requires remote inference"
        self.capture_source="snapshot"
        try:
            image=await async_get_image(hub.hass,self.cfg["camera"],timeout=10)
        except Exception:
            self.available=False
            raise RuntimeError("Camera snapshot unavailable")
        return time.time(),image.content

    async def sample(self):
        hub=self.hub
        previous_source=self.capture_source
        now,raw=await self.acquire()
        if previous_source!=self.capture_source:
            self.capture_epoch+=1
            self.boundary=now
            self.evidence.clear();self.frames.clear();self.parked_ocr.clear();self.plates.clear();self.plate_samples.clear()
        self.available=True
        if self.last_frame_at is not None and now<=self.last_frame_at:
            return
        self.last_frame_at=now
        async with hub.vision_lock:
            image=await hub.run(hub.vision.prepare,raw,self.cfg["roi"],self.cfg.get("masks",[]))
            ocr_image=await hub.run(hub.vision.prepare,raw,self.cfg.get("ocr_roi") or self.cfg["roi"],self.cfg.get("masks",[]))
            # Full snapshot digest includes camera overlays outside the occupancy crop.
            fingerprint=await hub.run(lambda:hashlib.sha256(raw).hexdigest())
            # Buffer the OCR zone even if occupancy ROI has not yet changed.
            ocr_jpeg=await hub.run(hub.vision.ocr_jpeg,ocr_image)
            candidate=await hub.run(evidence_frame,now,ocr_jpeg)
            self.evidence.append(candidate)
            if fingerprint==self.last_fingerprint:
                if self.capture_source!="rtsp":
                    if now-self.last_change>120:
                        self.available=False
                        raise RuntimeError("Possible frozen camera")
                    return
                # A freshly decoded RTSP frame may have the same pixels. Its capture
                # timestamp is independent for occupancy, but OCR still deduplicates.
            else:
                self.last_fingerprint=fingerprint; self.last_change=now
            stats=await hub.run(image.convert,"L")
            low,high=await hub.run(stats.getextrema)
            if high-low<20: raise RuntimeError("Unusable frame")
            signature=await hub.run(hub.vision.visual_signature,image)
            present=await hub.run(hub.vision.vehicle,image)
            self.error=None
            jpeg=await hub.run(hub.vision.jpeg,image)
            previous_positive=self.last_positive
            plate=None
            if not present and self.current and self.empty_reference is not None:
                distance=await hub.run(hub.vision.distance,signature,self.empty_reference)
                if distance>.85: present=None
            if present is False and not self.current:
                self.empty_reference=signature
            if present:
                parked=await hub.run(evidence_frame,now,jpeg)
                self.frames.append(parked)
                self.parked_ocr.append(candidate)
                # Arrival OCR is decoupled from occupancy confirmation. Periodic LOCAL
                # OCR remains available for late identification/replacement, never GPT.
                if self.current and not self.arrival_busy() and (self.ai_config()["mode"]!="cloud" or self.ai_config().get("ai_strategy")=="split") and (now-self.last_ocr>=10 or (self.machine.pending and self.machine.pending[0]=="replacement")):
                    try:
                        reading=await hub.run(hub.vision.read_plate,ocr_image)
                        if all(f.digest!=candidate.digest for f,_ in self.plate_samples):
                            self.plate_samples.append((candidate,reading))
                        self.plates=deque((v for _,v in self.plate_samples),maxlen=4)
                        plate,_=consensus(self.plates)
                    except Exception:
                        self.error="Local OCR unavailable"
                    self.last_ocr=now
            elif present is False:
                self.frames.clear();self.parked_ocr.clear();self.plates.clear();self.plate_samples.clear()
        if present:
            self.last_positive=jpeg
            self.last_positive_at=now
        self.latest=jpeg
        old=self.current
        was_recovering=self.machine.recovering
        event=await hub.run(self.machine.observe,present,now,plate)
        if event:
            action,sid=event
            if action in ("departure","replacement"):
                if self.arrival_context:
                    await self.publish_ready(self.arrival_context)
                    self.arrival_context=None
                if old and hub.cfg["photos"] and (previous_positive if action=="replacement" else self.last_positive):
                    name=await hub.run(hub.write_photo,previous_positive if action=="replacement" else self.last_positive)
                    await hub.run(hub.store.identify,old["id"],{"departure_photo":name})
            if action in ("arrival","replacement"):
                confirmed=time.time()
                row=await hub.run(hub.store.current,self.id)
                # Retain up to 30 s, but use only the last 10 s of approach evidence.
                # Recovery or replacement must not use frames of an earlier vehicle.
                first=row["arrival"]
                lower=max(self.boundary,first if was_recovering or action=="replacement" else first-10)
                values={"confirmed_at":confirmed}
                if row["plate"]:
                    values["identified_at"]=confirmed
                if hub.cfg["photos"]:
                    name=await hub.run(hub.write_photo,jpeg)
                    values.update(arrival_photo=name,arrival_photo_at=now)
                await hub.run(hub.store.identify,sid,values)
                self.current=await hub.run(hub.store.current,self.id)
                initial=self.evidence.between(lower,now)
                if action=="replacement":
                    initial=[candidate]
                self.arrival_context={"sid":sid,"first":first,"confirmed":confirmed,"lower":lower,
                    "capture_at":now,"capture_source":self.capture_source,"expected":row["plate"],
                    "ready":False,"sent_plate":None,"busy":True,"epoch":self.capture_epoch,
                    "vehicle_frames":[parked] if action=="replacement" else list(self.frames)}
                ctx=self.arrival_context
                self.last_event={"type":action,"session_id":sid,"at":confirmed}
                self.notify()
                hub.hass.bus.async_fire("skycom_ai_parking_"+action,self.arrival_payload(self.current,ctx))
                hub.spawn(self.arrival_pipeline(ctx,initial))
                hub.spawn(self.ready_deadline(ctx))
            else:
                self.current=await hub.run(hub.store.current,self.id)
                self.last_event={"type":action,"session_id":sid,"at":time.time()}
                self.notify()
                hub.hass.bus.async_fire("skycom_ai_parking_"+action,{"space_id":self.id,"session_id":sid})
            if action in ("departure","replacement"):
                self.boundary=now
                self.evidence.clear();self.frames.clear();self.parked_ocr.clear();self.plates.clear();self.plate_samples.clear()
                if action=="departure":
                    self.last_positive=None
                    self.capture_epoch+=1
                else:
                    self.evidence.append(candidate)
                    self.frames.append(parked)
                    self.parked_ocr.append(candidate)
        self.current=await hub.run(hub.store.current,self.id)
        if present and plate and self.current and not self.current["plate"]:
            value,confidence=consensus(self.plates)
            if value:
                matching=[f for f,v in self.plate_samples if normalize(v[0])==value and v[1] is not None and v[1]>=.90]
                if matching:
                    await self.apply_identification(self.current["id"],value,confidence,"local",max(matching,key=lambda f:f.quality))
                self.current=await hub.run(hub.store.current,self.id)
        if event or now-self.last_metrics>=60:
            self.metrics=await hub.run(self.metrics_sync,dt_util.now().replace(hour=0,minute=0,second=0,microsecond=0).timestamp(),dt_util.now().date().isoformat())
            self.last_metrics=now
        self.notify()

    def metrics_sync(self,midnight,day):
        store=self.hub.store
        row=store.rows("SELECT COUNT(*) AS visits FROM sessions WHERE space=? AND arrival>=?",(self.id,midnight))[0]
        recent=store.rows("SELECT departure,arrival,plate FROM sessions WHERE space=? AND departure IS NOT NULL ORDER BY departure DESC LIMIT 1",(self.id,))
        usage=store.rows("SELECT COUNT(CASE WHEN day=? THEN 1 END) AS calls,COALESCE(SUM(cost),0) AS cost FROM usage WHERE space=? AND substr(day,1,7)=?",(day,self.id,day[:7]))[0]
        return {"visits_today":row["visits"],"last_departure":recent[0]["departure"] if recent else None,"last_vehicle":recent[0]["plate"] if recent else None,"last_duration":round((recent[0]["departure"]-recent[0]["arrival"])/60,1) if recent else None,"api_calls_today":usage["calls"],"monthly_cost":usage["cost"]/1e6}

    async def manual(self):
        async with self.sample_lock:
            if self.hub.maintenance_pause:return
            await self.manual_locked()

    async def manual_locked(self):
        if self.hub.maintenance_pause or not (self.enabled and self.available and self.current): return
        sid=self.current["id"]
        if self.arrival_busy() or self.machine.state!="occupied" or not self.last_positive_at or time.time()-self.last_positive_at>30:
            await debug_write(self.hub.store,self.hub.run,"debug_add",self.id,sid,"decision",{"role":"plate","status":"skipped","validation":"manual_no_fresh_occupied_frame","reason":"manual"})
            return
        epoch=self.capture_epoch
        now=time.time()
        lower=max(self.current["arrival"],self.boundary,now-30)
        vehicle_frames=candidates(list(self.frames),lower,now,5)
        batch=self.parked_ocr.between(lower,now)
        # RTSP samples are already masked/cropped by inference. Fetch only during
        # a confirmed occupied visit and within the current capture epoch.
        if self.capture_source=="rtsp" and isinstance(self.hub.vision,RemoteVision):
            extra=await self.collect_stream({"epoch":epoch,"capture_source":"rtsp","lower":max(lower,self.last_positive_at-5)},min(now,self.last_positive_at))
            batch+=extra
        batch=candidates(batch,lower,now,5)
        if not batch:
            await debug_write(self.hub.store,self.hub.run,"debug_add",self.id,sid,"decision",{"role":"plate","status":"skipped","validation":"manual_no_ocr_evidence","reason":"manual"})
            return
        await self.identify_batch(sid,batch,"manual",epoch,vehicle_frames=vehicle_frames)
