"""HA lifecycle adapter. A single worker owns each camera's local state."""
from __future__ import annotations
import asyncio
import logging
import time
import uuid
from collections import deque
from pathlib import Path
from homeassistant.components.camera import async_get_image
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from .const import DEFAULTS, DEFAULT_INFERENCE_URLS
from .core import Store, Machine, consensus
from .vision import Vision, RemoteVision, local_runtime_available
from .cloud import recognize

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

    async def run(self,fn,*args):
        return await self.hass.async_add_executor_job(fn,*args)

    async def start(self):
        self.store=await self.run(Store,self.root/"parking.sqlite3")
        # Native ML wheels are unavailable on HA OS (musl); use the inference add-on there.
        await self.configure_vision()

        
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

    async def stop(self):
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
            paths=await self.run(self.store.purge,time.time(),int(self.cfg["history_days"]),int(self.cfg["photo_days"]))
            await self.run(self.remove_photos,paths)
            await asyncio.sleep(3600)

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

class Worker:
    def __init__(self,hub,cfg):
        self.hub,self.cfg=hub,cfg
        self.id=cfg["id"]; self.name=cfg["name"]
        self.machine=Machine(hub.store,self.id,hub.cfg["arrival_seconds"],hub.cfg["departure_seconds"])
        self.enabled=cfg.get("enabled",True); self.stopping=False
        self.wake=asyncio.Event(); self.listeners=set()
        self.current=None; self.available=False; self.error=None
        self.frames=deque(maxlen=5); self.plates=deque(maxlen=4)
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
                "last_event":self.last_event}

    async def loop(self):
        while not self.stopping:
            failed=False
            try:
                if self.enabled: await self.sample()
                else:
                    await self.hub.run(self.machine.observe,None,time.time())
                    self.notify()
            except Exception as exc:
                self.error=str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__
                failed=True
                await self.hub.run(self.machine.observe,None,time.time())
                self.notify()
                _LOG.debug("Parking observation failed: %s",self.error)
            delay=2 if self.machine.state in ("arrival_pending","departure_pending") else (self.hub.cfg["occupied_interval"] if self.machine.state=="occupied" else self.hub.cfg["trigger_interval"] if self.cfg.get("trigger") else self.hub.cfg["empty_interval"])
            if failed or not self.available or not self.enabled: delay=30
            try: await asyncio.wait_for(self.wake.wait(),delay)
            except TimeoutError: pass
            self.wake.clear()

    async def sample(self):
        hub=self.hub; now=time.time()
        try:
            frame=await async_get_image(hub.hass,self.cfg["camera"],timeout=10)
        except Exception:
            self.available=False
            raise RuntimeError("Camera snapshot unavailable")
        # "Camera available" reflects the camera only, not the inference pipeline.
        self.available=True
        async with hub.vision_lock:
            image=await hub.run(hub.vision.prepare,frame.content,self.cfg["roi"],self.cfg.get("masks",[]))
            fingerprint=await hub.run(hub.vision.fingerprint,image)
            if fingerprint==self.last_fingerprint:
                if now-self.last_change>120:
                    self.available=False
                    raise RuntimeError("Possible frozen camera")
                # Identical samples are not independent observations.
                return
            self.last_fingerprint=fingerprint; self.last_change=now
            # Gross underexposure/overexposure is not evidence of empty parking.
            stats=await hub.run(image.convert,"L")
            low,high=await hub.run(stats.getextrema)
            if high-low<20: raise RuntimeError("Unusable frame")
            signature=await hub.run(hub.vision.visual_signature,image)
            present=await hub.run(hub.vision.vehicle,image)
            self.error=None
            jpeg=await hub.run(hub.vision.jpeg,image)
            plate=None
            previous_positive=self.last_positive
            # A large visual change with a detector miss while occupied is ambiguous
            # unless we also have an empty reference; do not infer departure from occlusion.
            if not present and self.current and self.empty_reference is not None:
                distance=await hub.run(hub.vision.distance,signature,self.empty_reference)
                if distance>.85: present=None
            if present is False and not self.current:
                self.empty_reference=signature
            if present:
                self.frames.append((fingerprint,jpeg))
                # Periodic LOCAL OCR only, never periodic GPT. Accelerate pending arrival.
                if hub.cfg["mode"]!="cloud" and (not self.current or now-self.last_ocr>=10):
                    try:
                        result=await hub.run(hub.vision.read_plate,image)
                        self.plates.append(result)
                        plate,_=consensus(self.plates)
                    except Exception as exc:
                        self.error=str(exc) if isinstance(exc,RuntimeError) else "Local OCR unavailable"
                    self.last_ocr=now
            elif present is False:
                self.plates.clear()
        if present:
            self.last_positive=jpeg
        self.latest=jpeg; self.available=True
        event=await hub.run(self.machine.observe,present,now,plate)
        if event:
            action,sid=event
            old=self.current
            if action in ("departure","replacement") and old and hub.cfg["photos"] and (previous_positive if action=="replacement" else self.last_positive):
                name=await hub.run(hub.write_photo,previous_positive if action=="replacement" else self.last_positive)
                await hub.run(hub.store.identify,old["id"],{"departure_photo":name})
            if action in ("arrival","replacement"):
                if hub.cfg["photos"]:
                    name=await hub.run(hub.write_photo,jpeg)
                    await hub.run(hub.store.identify,sid,{"arrival_photo":name})
                hub.spawn(self.identify(sid,list(self.frames),list(self.plates),"arrival"))
            if action in ("departure","replacement"):
                self.frames.clear(); self.plates.clear()
                if action=="departure": self.last_positive=None
                else: self.frames.append((fingerprint,jpeg))
            self.last_event={"type":action,"session_id":sid,"at":now}
            hub.hass.bus.async_fire("skycom_ai_parking_"+action,{"space_id":self.id,"session_id":sid})
        self.current=await hub.run(hub.store.current,self.id)
        if present and plate and self.current and not self.current["plate"]:
            value,confidence=consensus(self.plates)
            if value:
                await hub.run(hub.store.identify,self.current["id"],{"plate":value,"confidence":confidence,"source":"local"})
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

    async def identify(self,sid,frames,plates,reason):
        hub=self.hub
        plate,conf=consensus(plates)
        cfg=hub.cfg
        values={}
        if plate:
            values={"plate":plate,"confidence":conf,"source":"local"}
            known=await hub.run(hub.store.rows,"SELECT * FROM vehicles WHERE plate=?",(plate,))
            if known:
                values.update({k:known[0][k] for k in ("make","model","color") if known[0][k]})
            await hub.run(hub.store.identify,sid,values)
        else: known=[]
        if frames and cfg["mode"]!="local" and (reason=="manual" or cfg["mode"]=="cloud" or not plate or (cfg["mode"]=="enhanced" and not known)):
            from io import BytesIO
            from PIL import Image
            def prepare(data):
                image=Image.open(BytesIO(data)); image.thumbnail((1024,768))
                return hub.vision.jpeg(image)
            async def call(data,why):
                if not self.enabled or self.stopping or hub.cfg["mode"]=="local": return None
                current=await hub.run(hub.store.current,self.id)
                if not current or current["id"]!=sid:return None
                jpeg=await hub.run(prepare,data)
                async with hub.ai_lock:
                    if hub.cfg["mode"]=="local":return None
                    return await recognize(async_get_clientsession(hub.hass),hub.store,hub.run,dict(hub.cfg),sid,self.id,dt_util.now().date().isoformat(),why,jpeg)
            result=await call(frames[-1][1],reason)
            if result:
                candidate=result.pop("plate",None)
                if plate: result["source"]="local+cloud"
                await hub.run(hub.store.identify,sid,result)
                # Independent frames and bounded second attempt. Never silently accept a
                # single language-model reading. Cloud consensus remains an estimate.
                if not plate and candidate and len(frames)>=2 and reason=="arrival":
                    await asyncio.sleep(15)
                    current=await hub.run(hub.store.current,self.id)
                    if current and current["id"]==sid and not current["plate"]:
                        second=await call(frames[-2][1],"retry")
                        if second and second.get("plate")==candidate:
                            await hub.run(hub.store.identify,sid,{"plate":candidate,"source":"cloud_consensus","confidence":None})
        self.current=await hub.run(hub.store.current,self.id)
        self.notify()

    async def manual(self):
        if self.enabled and self.available and self.current and self.frames:
            await self.identify(self.current["id"],list(self.frames),list(self.plates),"manual")
