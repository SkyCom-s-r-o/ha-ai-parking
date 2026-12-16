"""Run inside the official HA Core container to check real imports and flow schema."""
import asyncio
import sys
from unittest.mock import AsyncMock, patch
sys.path.insert(0,"/workspace")
from custom_components.skycom_ai_parking.config_flow import Flow

async def main():
    flow=Flow()
    flow.context={}
    with patch.object(Flow,"async_set_unique_id",new_callable=AsyncMock), patch.object(Flow,"_abort_if_unique_id_configured"):
        result=await flow.async_step_user()
    assert result["step_id"]=="user"
    assert result["data_schema"]({"name":"Parking","camera":"camera.test"})["camera"]=="camera.test"
    from custom_components.skycom_ai_parking import api, runtime
    assert api.request is not None and runtime.Hub is not None
    from types import SimpleNamespace
    from custom_components.skycom_ai_parking.sensor import ParkingSensor
    worker=SimpleNamespace(id="example",name="Example",error=None,cfg={"camera":"camera.example"},
                           current=None,capture_source="snapshot",capture_error=None,last_frame_at=None,
                           evidence=SimpleNamespace(frames=[]),
                           available=True,enabled=True,last_change=0,last_event=None,
                           hub=SimpleNamespace(vision=SimpleNamespace(url="http://private-host:8099")))
    status=ParkingSensor(worker,"status","Status")
    attrs=status.extra_state_attributes
    assert attrs=={"error":None,"camera":"camera.example","camera_available":True,"enabled":True,
                   "inference":"remote","last_frame_change":None,"last_event":None,
                   "capture_source":"snapshot","capture_error":None,"last_frame_at":None,"buffer_frames":0,
                   "confirmed_at":None,"identified_at":None,"arrival_photo_at":None}
    worker.last_change=1700000000
    worker.last_event={"type":"arrival","session_id":"private-session"}
    worker.error="Inference service unreachable"
    worker.available=False
    attrs=status.extra_state_attributes
    assert attrs["last_frame_change"]=="2023-11-14T22:13:20+00:00"
    assert attrs["last_event"]=="arrival" and attrs["error"]==worker.error
    assert attrs["camera_available"] is False
    assert "private-host" not in str(attrs) and "private-session" not in str(attrs)
    worker.hub.vision=SimpleNamespace()
    assert status.extra_state_attributes["inference"]=="local"
    assert ParkingSensor(worker,"plate","License plate").extra_state_attributes is None
    await check_arrival_pipeline()
    await check_split_pipeline()
    await check_ocr_zones()
    await check_lifecycle()
    print("HA config flow, runtime imports, status diagnostics and arrival pipeline OK")

async def check_arrival_pipeline():
    import tempfile
    import time
    from io import BytesIO
    from pathlib import Path
    from types import SimpleNamespace
    from PIL import Image, ImageDraw
    from custom_components.skycom_ai_parking.arrival import ArrivalMixin
    from custom_components.skycom_ai_parking.capture import frame
    from custom_components.skycom_ai_parking.core import Store
    from custom_components.skycom_ai_parking.photo_view import ArrivalPhotoView
    from homeassistant.components.http import KEY_HASS, KEY_HASS_USER
    from aiohttp import web

    class FakeWorker(ArrivalMixin):
        def notify(self): pass

    class FakeRequest(dict):
        pass

    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"test.sqlite")
        now=time.time()
        sid=store.transition("a",now-3,"arrival")
        store.identify(sid,{"confirmed_at":now})
        events=[]
        async def run(fn,*args):
            return await asyncio.to_thread(fn,*args)
        worker=FakeWorker()
        worker.id="a";worker.enabled=True;worker.stopping=False;worker.capture_epoch=1
        worker.publish_lock=asyncio.Lock()
        worker.hub=SimpleNamespace(store=store,run=run,cfg={"mode":"local","photos":False},
             hass=SimpleNamespace(bus=SimpleNamespace(async_fire=lambda name,data:events.append((name,data)))))
        ctx={"sid":sid,"confirmed":now,"capture_at":now,"ready":False,"sent_plate":None,"busy":True,"epoch":1}
        worker.arrival_context=ctx
        def image(i):
            im=Image.new("RGB",(128,64),"white")
            ImageDraw.Draw(im).rectangle((10+i,10,90,35),fill="black")
            b=BytesIO();im.save(b,format="JPEG")
            return b.getvalue()
        a,b=frame(now-4,image(1)),frame(now-1,image(5))
        await worker.publish_ready(ctx)
        await worker.publish_ready(ctx)
        assert len(events)==1 and events[0][1]["plate"] is None
        await worker.resolve_batch(sid,[a,b],[(a,("XX123XX",.99)),(b,("XX123XX",.97))],
                                   {},"arrival",None,1)
        assert store.current("a")["plate"]=="XX123XX"
        assert store.current("a")["identified_at"] is not None
        assert len(events)==2 and events[1][0]=="skycom_ai_parking_plate_identified"
        assert events[0][1]["notification_tag"]==events[1][1]["notification_tag"]
        assert events[1][1]["photo_url"] is None
        assert store.totals("2026-12-15")["month"]==0
        worker.capture_epoch=2
        assert not await worker.apply_identification(sid,"XX456XX",.99,"local",a,1)
        req=FakeRequest({KEY_HASS_USER:SimpleNamespace(is_admin=False)})
        try:
            await ArrivalPhotoView().get(req,sid)
            raise AssertionError("Unauthorized request allowed")
        except web.HTTPForbidden:
            pass
        store.close()

async def check_split_pipeline():
    import tempfile,time
    from io import BytesIO
    from pathlib import Path
    from types import SimpleNamespace
    from PIL import Image,ImageDraw
    from custom_components.skycom_ai_parking.arrival import ArrivalMixin
    from custom_components.skycom_ai_parking.capture import frame
    from custom_components.skycom_ai_parking.const import DEFAULTS
    from custom_components.skycom_ai_parking.core import Store
    from custom_components.skycom_ai_parking import split_ai
    class Worker(ArrivalMixin):
        def notify(self):pass
    async def run(fn,*args):
        return await asyncio.to_thread(fn,*args)
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"db")
        now=time.time()
        def jpeg(n):
            im=Image.new("RGB",(200,100),"white")
            ImageDraw.Draw(im).rectangle((40+n,25,100+n,48),fill="black")
            b=BytesIO();im.save(b,format="JPEG");return b.getvalue()
        a,b=frame(now-2,jpeg(1)),frame(now-1,jpeg(4))
        cfg={**DEFAULTS,"mode":"enhanced","ai_strategy":"split","ollama_cloud_key":"fake"}
        w=Worker()
        w.id="a";w.cfg={};w.enabled=True;w.stopping=False;w.capture_epoch=1
        w.frames=[a,b];w.arrival_context=None;w.publish_lock=asyncio.Lock()
        w.hub=SimpleNamespace(store=store,run=run,cfg=cfg,ai_lock=asyncio.Lock(),vision_lock=asyncio.Lock(),
            vision=SimpleNamespace(vehicle_details=lambda im:{"present":True,"bbox":[20,10,180,90]}),
            hass=SimpleNamespace())
        sent=[]
        async def mock_recognize(client,store,executor,cfg,sid,space,day,reason,jpeg,role,alternate=False):
            rid=store.reserve(sid,space,day,reason,1,100,100,"mock","ollama_cloud",role)
            if not rid:return None
            sent.append(role)
            store.finish(rid,"completed",1,1,1,.1,True)
            return {"plate":"BA123XY"} if role=="plate" else {"make":"Test","model":"X"}
        def session(space="a"):
            w.id=space
            sid=store.transition(space,now-3,"arrival")
            store.identify(sid,{"confirmed_at":now})
            return sid
        details={f.digest:{"bbox":[40,25,105,48],"confidence":.4} for f in (a,b)}
        with patch.object(split_ai,"recognize_role",side_effect=mock_recognize),patch.object(split_ai,"async_get_clientsession",return_value=None):
            sid=session()
            await w.resolve_batch(sid,[a,b],[(a,(None,None)),(b,(None,None))],details,"arrival",None,1)
            assert store.current("a")["plate"]=="BA123XY" and sent==["plate","plate"],sent
            assert store.current("a")["make"] is None
            sid=session("b");sent.clear()
            await w.resolve_batch(sid,[a,b],[(a,("BA123XY",.99)),(b,("BA123XY",.97))],details,"arrival",None,1)
            assert sent==["vehicle"] and store.current("b")["make"]=="Test",sent
            sid=session("c");sent.clear()
            w.cfg={"ai_override":{"mode":"local"}}
            await w.resolve_batch(sid,[a,b],[(a,(None,None)),(b,(None,None))],details,"arrival",None,1)
            assert not sent
            w.cfg={}
            sid=session("d");sent.clear()
            await w.resolve_batch(sid,[a,b],[(a,(None,None)),(b,(None,None))],{},"arrival",None,1)
            assert sent==["vehicle"] and store.current("d")["plate"] is None
        store.close()

async def check_ocr_zones():
    """Exercise actual periodic and manual worker paths, not just crop helpers."""
    import tempfile,time
    from io import BytesIO
    from pathlib import Path
    from types import SimpleNamespace
    from PIL import Image,ImageDraw
    from custom_components.skycom_ai_parking.runtime import Worker
    from custom_components.skycom_ai_parking.vision import Vision
    from custom_components.skycom_ai_parking.const import DEFAULTS
    from custom_components.skycom_ai_parking.core import Store
    async def run(fn,*args):
        return await asyncio.to_thread(fn,*args)
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"db")
        store.transition("a",time.time()-60,"arrival")
        calls=[]
        class LocalVision(Vision):
            def visual_signature(self,image):return None
            def vehicle(self,image):calls.append(("vehicle",image.size));return True
            def read_plate(self,image):calls.append(("plate",image.size));return None,None
        vision=LocalVision(tmp)
        hub=SimpleNamespace(store=store,cfg=dict(DEFAULTS),vision=vision,run=run,vision_lock=asyncio.Lock(),maintenance_pause=False)
        roi=[[0,0],[1,0],[1,1],[0,1]]
        ocr=[[.25,.25],[.75,.25],[.75,.75],[.25,.75]]
        masks=[[[.3,.3],[.4,.3],[.4,.4],[.3,.4]]]
        w=Worker(hub,{"id":"a","name":"Example","camera":"camera.example","roi":roi,"ocr_roi":ocr,"masks":masks})
        w.current=store.current("a")
        im=Image.new("RGB",(800,400),"white")
        ImageDraw.Draw(im).rectangle((220,120,540,260),fill="black")
        b=BytesIO();im.save(b,format="JPEG");raw=b.getvalue()
        expected=vision.prepare(raw,ocr,masks)
        w.acquire=AsyncMock(return_value=(time.time(),raw))
        await w.sample()
        assert calls==[("vehicle",(800,400)),("plate",expected.size)],calls
        assert w.machine.state=="occupied"
        assert w.plate_samples[0][0].digest==w.parked_ocr.frames[0].digest
        w.identify_batch=AsyncMock()
        await w.manual()
        args=w.identify_batch.call_args.args
        kwargs=w.identify_batch.call_args.kwargs
        assert args[0]==w.current["id"] and args[2]=="manual"
        with Image.open(BytesIO(args[1][0].jpeg)) as plate:
            assert plate.size==expected.size
            assert max(plate.getpixel((55,30)))<10
        with Image.open(BytesIO(kwargs["vehicle_frames"][0].jpeg)) as vehicle:
            assert vehicle.size==(800,400)
        store.close()

async def check_lifecycle():
    from types import SimpleNamespace
    from custom_components.skycom_ai_parking.lifecycle import Lifecycle
    from custom_components.skycom_ai_parking.const import VERSION
    from custom_components.skycom_ai_parking.lifecycle_plan import PROTOCOL
    slug="local_skycom_ai_parking_inference"
    class Journal:
        def __init__(self):self.saved=[]
        async def async_save(self,d):self.saved.append(dict(d))
    class FakeLifecycle(Lifecycle):
        def __init__(self):
            self.hub=SimpleNamespace(maintenance_pause=False,cfg={},quiesce=AsyncMock(),resume_monitoring=lambda: setattr(self.hub,"maintenance_pause",False))
            self.data={"phase":"idle","history":[],"auto":False,"integration_id":"","addon_id":"","target":"0.6.0"}
            self.lock=asyncio.Lock();self.storage=Journal();self.task=None
            self.calls=[];self.fail_backup=False;self.fail_addon=False
            self.items={"integration":[{"id":"update.integration","installed":VERSION,"latest":"v0.6.0","available":True,"progress":False,"install":True,"auto_update":False,"specific":True,"state":"on"}],
                        "addon":[{"id":"update.addon","installed":VERSION,"latest":"0.6.0","available":True,"progress":False,"install":True,"auto_update":False,"specific":False,"state":"on","slug":slug}]}
        def candidates(self):return self.items
        async def service(self,domain,name,data,context=None,response=False):
            self.calls.append((domain,name,data))
            if name=="backup_full":return {} if self.fail_backup else {"backup":"test-backup"}
            if name=="install":
                if self.fail_addon and data["entity_id"]=="update.addon":raise RuntimeError("test")
                for group in self.items.values():
                    for item in group:
                        if item["id"]==data["entity_id"]:item["installed"]="0.6.0";item["state"]="off"
        async def health(self):return {"ok":True,"protocol":PROTOCOL,"version":self.items["addon"][0]["installed"],"slug":slug}
        async def wait_install(self,entity,target,timeout=180):pass
        async def wait_health(self,target=None):assert (await self.health())["version"]==target
    for fail_backup,fail_addon,expected in [(False,False,"restart_required"),(True,False,"failed"),(False,True,"failed")]:
        l=FakeLifecycle();l.fail_backup=fail_backup;l.fail_addon=fail_addon;l.hub.maintenance_pause=True
        await l.execute(l.items["integration"][0],l.items["addon"][0],{"target":"0.6.0","integration":True,"addon":True},None)
        assert l.data["phase"]==expected,l.data
        assert l.hub.maintenance_pause
        assert l.calls[0][:2]==("hassio","backup_full")
        if fail_backup:assert len(l.calls)==1
        elif fail_addon:assert len(l.calls)==2
        else:
            assert l.data["backup"]=="test-backup"
            assert l.calls[1]==("update","install",{"entity_id":"update.addon"})
            assert l.calls[2]==("update","install",{"entity_id":"update.integration","version":"v0.6.0"})
        assert l.storage.saved

asyncio.run(main())
