"""Split vehicle/plate recognition. Local consensus first; no stationary cloud loop."""
import time
from io import BytesIO
from .capture import candidates,plate_quality,role_crop
from .core import normalize
from .cloud import recognize_role,role_config,debug_write
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

async def resolve_split(worker,sid,batch,readings,details,reason,epoch,cfg,vehicle_frames=None):
    hub=worker.hub
    # Freeze full vehicle ROI candidates before awaiting local or cloud OCR.
    vehicle_frames=list(worker.frames) if vehicle_frames is None else list(vehicle_frames)
    async def decision(role,why):
        await debug_write(hub.store,hub.run,"debug_add",worker.id,sid,"decision",{"role":role,"status":"skipped","validation":why})
    if cfg["mode"]=="local":
        await decision("plate","local_mode");return
    if not await worker.active(sid,epoch):return
    row=await worker.session_row(sid)
    if not row or row.get("source")=="manual":return
    # Retain exact profile snapshot and never send a frame after camera/profile changes.
    async def call(jpeg,role,alternate=False,source=None,detail=None):
        if not jpeg:return None
        async with hub.ai_lock:
            if not await worker.active(sid,epoch) or worker.ai_config()!=cfg:return None
            context={}
            if getattr(hub.store,"debug_enabled",False) and source:
                context["debug_context"]={"capture_at":source.at,**{k:v for k,v in (detail or {}).items() if k in ("bbox","confidence","plate","method")}}
            return await recognize_role(async_get_clientsession(hub.hass),hub.store,hub.run,cfg,sid,worker.id,
                dt_util.now().date().isoformat(),reason,jpeg,role,alternate,**context)
    # Only use distinct, locally detected plate crops. An unsupported or ambiguous
    # detector must not cause the entire frame to be sent to a plate provider.
    strong={normalize(p) for _,(p,c) in readings if c is not None and c>=.90 and normalize(p)}
    if len(strong)>1:return
    if not row["plate"] and not (role_config(cfg,"plate") or role_config(cfg,"plate",True)):
        await decision("plate","provider_not_configured")
    if not row["plate"] and (role_config(cfg,"plate") or role_config(cfg,"plate",True)):
        pool=[]
        for f in candidates(batch,min((f.at for f in batch),default=0),time.time(),10):
            d=details.get(f.digest,{})
            if d.get("bbox") and not d.get("ambiguous"):
                jpeg=await hub.run(role_crop,f,d,"plate",cfg.get("plate_padding",.30),cfg.get("plate_min_width",600))
                if jpeg:pool.append((await hub.run(plate_quality,f,d),f,jpeg))
        pool.sort(key=lambda x:x[0],reverse=True)
        if not pool:await decision("plate","no_plate_crop")
        if pool:
            _,first,jpeg=pool[0]
            other=next((x for x in pool[1:] if abs(x[1].at-first.at)>=.25 and x[2]!=jpeg),None)
            if not other and not any(f.digest!=first.digest and abs(f.at-first.at)>=.25 and c is not None and c>=.90 and normalize(p) for f,(p,c) in readings):
                await decision("plate","no_independent_evidence")
            # If no independent evidence exists, keep unknown without spending money.
            if other or any(f.digest!=first.digest and abs(f.at-first.at)>=.25 and c is not None and c>=.90 and normalize(p) for f,(p,c) in readings):
                primary=bool(role_config(cfg,"plate"))
                result=await call(jpeg,"plate",not primary,first,details.get(first.digest))
                value=normalize((result or {}).get("plate"))
                local_match=bool(value and strong=={value} and any(f.digest!=first.digest and abs(f.at-first.at)>=.25 and c is not None and c>=.90 and normalize(p)==value for f,(p,c) in readings))
                if value and (not strong or value in strong):
                    if local_match:
                        await worker.apply_identification(sid,value,None,"cloud_consensus",first,epoch)
                    elif other:
                        # Two independently captured frames. The existing persistent
                        # session cap also includes all other provider/task calls.
                        _,second,second_jpeg=other
                        alternate=bool(role_config(cfg,"plate",True))
                        verify=await call(second_jpeg,"plate",alternate,second,details.get(second.digest))
                        if verify and normalize(verify.get("plate"))==value:
                            await worker.apply_identification(sid,value,None,"cloud_consensus",first,epoch)
                elif strong and primary and role_config(cfg,"plate",True):
                    # An alternate provider may corroborate independent strong local OCR.
                    # Prefer the crop that has a different strong local reading.
                    alternate_crops=[(f,j) for _,f,j in pool if any(
                        local.digest!=f.digest and abs(local.at-f.at)>=.25 and c is not None and c>=.90 and normalize(p) in strong
                        for local,(p,c) in readings)]
                    if alternate_crops:
                        second,second_jpeg=alternate_crops[0]
                    else:
                        second,second_jpeg=first,None
                    verify=await call(second_jpeg,"plate",True,second,details.get(second.digest))
                    value=normalize((verify or {}).get("plate"))
                    if value and strong=={value} and any(f.digest!=second.digest and abs(f.at-second.at)>=.25 and c is not None and c>=.90 and normalize(p)==value for f,(p,c) in readings):
                        await worker.apply_identification(sid,value,None,"cloud_consensus",second,epoch)
    if not await worker.active(sid,epoch):return
    row=await worker.session_row(sid)
    if not row or row.get("source")=="manual":return
    # Eco mode is plate-only; enhanced/cloud enrich missing vehicle metadata.
    if not row["plate"]:await decision("plate","plate_not_confirmed")
    if reason!="manual" and cfg["mode"]=="eco":return
    if all(row.get(k) for k in ("make","model","color","vehicle_type")):return
    if not role_config(cfg,"vehicle") and not role_config(cfg,"vehicle",True):return
    # Do not use a previous vehicle's approach images for the make/model.
    end=(row.get("confirmed_at") or time.time())+15 if reason!="manual" else time.time()
    frames=candidates(vehicle_frames,row["arrival"],end,5)
    for f in frames:
        if not await worker.active(sid,epoch):return
        def detect():
            from PIL import Image
            with Image.open(BytesIO(f.jpeg)) as im:
                return hub.vision.vehicle_details(im.convert("RGB"))
        try:
            async with hub.vision_lock:detail=await hub.run(detect)
            jpeg=await hub.run(role_crop,f,detail,"vehicle")
        except Exception:
            worker.error="Vehicle crop unavailable; update inference app"
            return
        await debug_write(hub.store,hub.run,"debug_add",worker.id,sid,"vehicle_detection",{"capture_at":f.at,"bbox":detail.get("bbox"),"ambiguous":detail.get("ambiguous"),"status":"detected" if jpeg else "no_bbox"},f.jpeg)
        if not jpeg:continue
        alternate=not bool(role_config(cfg,"vehicle"))
        result=await call(jpeg,"vehicle",alternate,f,detail)
        if not result and not alternate and role_config(cfg,"vehicle",True):
            result=await call(jpeg,"vehicle",True,f,detail)
        if result and await worker.active(sid,epoch):
            row=await worker.session_row(sid)
            if row:
                fields={k:v for k,v in result.items() if not row.get(k)}
                if fields:
                    await hub.run(hub.store.identify_current,worker.id,sid,fields)
        break
    worker.current=await hub.run(hub.store.current,worker.id)
    worker.notify()
