"""Offline provider payloads, privacy cropping and shared metering."""
import asyncio
import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from PIL import Image,ImageDraw
from custom_components.skycom_ai_parking.ai_config import profile,profile_values,validate_profile,local_url
from custom_components.skycom_ai_parking.const import DEFAULTS
from custom_components.skycom_ai_parking.core import Store
from custom_components.skycom_ai_parking.cloud import recognize_role,parse_role,role_config
from custom_components.skycom_ai_parking.capture import frame,role_crop

class FakeResponse:
    def __init__(self,body,status=200):self.body,self.status=body,status
    async def __aenter__(self):return self
    async def __aexit__(self,*args):return False
    async def json(self):return self.body

class Client:
    def __init__(self,body,status=200):self.body,self.status=body,status;self.calls=[]
    def post(self,url,**kwargs):
        self.calls.append((url,kwargs))
        return FakeResponse(self.body,self.status)

async def run(fn,*args):
    return await asyncio.to_thread(fn,*args)

class ProfileTests(unittest.TestCase):
    def test_inheritance_and_no_secret_override(self):
        global_cfg={**DEFAULTS,"api_key":"global","mode":"enhanced"}
        cam=profile(global_cfg,{"mode":"local","api_key":"private","daily_limit":100})
        self.assertEqual(cam["mode"],"local")
        self.assertEqual(cam["api_key"],"global")
        self.assertEqual(cam["daily_limit"],DEFAULTS["daily_limit"])
        self.assertEqual(profile(global_cfg,None)["mode"],"enhanced")
        self.assertNotIn("api_key",profile_values({"api_key":"secret","mode":"eco"}))
    def test_validation(self):
        for d in ({"mode":"bogus"},{"plate_input_price":float("nan")},{"vehicle_model":"bad model"},{"plate_provider":"bogus"}):
            with self.assertRaises(ValueError):profile_values(d)
        with self.assertRaises(ValueError):validate_profile(profile(DEFAULTS,{"plate_provider":"ollama_local","plate_model":"gemma4:cloud"}))
        with self.assertRaises(ValueError):validate_profile(profile(DEFAULTS,{"plate_input_price":0}))
        for url in ("https://ollama.com","http://user:pw@localhost","http://host/path","ftp://host"):
            with self.assertRaises(ValueError):local_url(url)
        self.assertEqual(local_url("http://localhost:11434/"),"http://localhost:11434")
    def test_strict_role_parsing(self):
        self.assertEqual(parse_role("plate","BA123XY"),{"plate":"BA123XY"})
        for value in ("BA 123 XY","BA-123XY",'"BA 123XY"'):
            self.assertEqual(parse_role("plate",value),{"plate":"BA123XY"})
        for value in ("BA12?XY","Timestamp 123","BA123XY\nother","null","?","12345678","Plate: BA123XY","BA123XY.","BA123XY or TT123XY"):
            self.assertIsNone(parse_role("plate",value))
        self.assertEqual(parse_role("vehicle",'{"make":"Test","body_type":"sedan","plate":"BA123XY","model":null}'),{"make":"Test","vehicle_type":"sedan"})
        self.assertIsNone(parse_role("vehicle",'{"model":"unknown"}'))
    def test_no_full_frame_fallback(self):
        im=Image.new("RGB",(640,360),"white")
        ImageDraw.Draw(im).rectangle((220,150,420,210),fill="black")
        b=BytesIO();im.save(b,format="JPEG")
        f=frame(time.time(),b.getvalue())
        for d in ({},{"bbox":[220,150,420,210],"ambiguous":True},{"bbox":[-1,0,9,10]}):
            self.assertIsNone(role_crop(f,d,"plate"))
        crop=role_crop(f,{"bbox":[220,150,420,210]},"plate",.10,0)
        with Image.open(BytesIO(crop)) as out:self.assertEqual(out.size,(240,72))
        crop=role_crop(f,{"bbox":[220,150,420,210]},"plate")
        with Image.open(BytesIO(crop)) as out:self.assertEqual(out.width,600)
        for values in ({"plate_padding":.6},{"plate_min_width":1025},{"plate_min_width":1.5}):
            with self.assertRaises(ValueError):profile_values(values)
    def test_off_does_not_use_fallback(self):
        cfg=profile(DEFAULTS,{"vehicle_provider":"off","fallback_provider":"ollama_cloud"})
        cfg["ollama_cloud_key"]="key"
        self.assertIsNone(role_config(cfg,"vehicle",True))

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.tmp.name)/"db")
        self.sid=self.store.transition("a",time.time(),"arrival")
        self.cfg={**DEFAULTS,"mode":"enhanced","ai_strategy":"split","ollama_cloud_key":"cloud-key","api_key":"openai-key"}
    async def asyncTearDown(self):
        self.store.close();self.tmp.cleanup()
    async def call(self,client,role="plate",cfg=None,alternate=False):
        return await recognize_role(client,self.store,run,cfg or self.cfg,self.sid,"a","2026-12-15","arrival",b"jpeg",role,alternate)
    def reply(self,text="BA123XY"):
        return {"message":{"content":text},"prompt_eval_count":200,"eval_count":10,"done":True,"done_reason":"stop"}
    async def test_cloud_payload_usage_and_shared_cap(self):
        c=Client(self.reply())
        self.assertEqual(await self.call(c),{"plate":"BA123XY"})
        url,kw=c.calls[0]
        self.assertEqual(url,"https://ollama.com/api/chat")
        self.assertEqual(kw["headers"],{"Authorization":"Bearer cloud-key"})
        self.assertEqual(kw["json"]["model"],"gemma4:31b")
        self.assertFalse(kw["json"]["stream"])
        self.assertFalse(kw["allow_redirects"])
        self.assertNotIn("format",kw["json"])
        self.assertEqual(kw["json"]["messages"][0]["images"],["anBlZw=="])
        self.assertEqual(await self.call(Client(self.reply('{"make":"Test","model":"X","color":"silver","body_type":"sedan"}')),"vehicle"),{"make":"Test","model":"X","color":"silver","vehicle_type":"sedan"})
        self.assertIsNone(await self.call(c))
        self.assertEqual(len(c.calls),1)
        rows=self.store.rows("SELECT * FROM usage")
        self.assertEqual([r["task"] for r in rows],["plate","vehicle"])
        self.assertEqual(rows[0]["cost"],32)
        self.assertEqual(rows[0]["valid"],1)
        self.assertGreaterEqual(rows[0]["latency"],0)
        self.assertEqual(len(self.store.usage_breakdown("2026-12-15")),2)
    async def test_invalid_is_billed_and_missing_usage_keeps_reservation(self):
        c=Client(self.reply("BA12?XY"))
        self.assertIsNone(await self.call(c))
        self.assertEqual(self.store.rows("SELECT state,cost FROM usage")[0],{"state":"invalid_response","cost":32})
        c=Client({"message":{"content":"BA123XY"},"done":True})
        self.assertEqual(await self.call(c),{"plate":"BA123XY"})
        row=self.store.rows("SELECT * FROM usage ORDER BY created DESC")[0]
        self.assertGreater(row["cost"],32)
        self.assertIsNone(row["input_tokens"])
    async def test_local_has_no_cloud_cost_and_can_use_large_context(self):
        cfg={**self.cfg,"plate_provider":"ollama_local","plate_model":"gemma4:e4b","daily_limit":0,"monthly_limit":0,"ollama_context":16384}
        c=Client(self.reply())
        self.assertEqual(await self.call(c,cfg=cfg),{"plate":"BA123XY"})
        url,kw=c.calls[0]
        self.assertEqual(url,"http://localhost:11434/api/chat")
        self.assertEqual(kw["headers"],{})
        self.assertEqual(kw["json"]["options"]["num_ctx"],16384)
        self.assertEqual(self.store.totals("2026-12-15")["month"],0)
    async def test_openai_alternate_and_global_limit(self):
        cfg={**self.cfg,"fallback_provider":"openai","fallback_model":"example-model","fallback_input_price":1,"fallback_output_price":2}
        c=Client({"status":"completed","usage":{"input_tokens":100,"output_tokens":5},"output":[{"content":[{"type":"output_text","text":"BA123XY"}]}]})
        self.assertEqual(await self.call(c,cfg=cfg,alternate=True),{"plate":"BA123XY"})
        self.assertEqual(c.calls[0][0],"https://api.openai.com/v1/responses")
        self.assertFalse(c.calls[0][1]["json"]["store"])
        self.assertEqual(self.store.rows("SELECT cost FROM usage")[0]["cost"],110)
        c=Client(self.reply())
        self.assertIsNone(await self.call(c,cfg={**cfg,"daily_limit":0}))
        self.assertFalse(c.calls)
    async def test_failed_network_keeps_reservation(self):
        c=Client({},302)
        self.assertIsNone(await self.call(c))
        row=self.store.rows("SELECT * FROM usage")[0]
        self.assertEqual(row["state"],"unknown_outcome")
        self.assertGreater(row["cost"],0)

    async def test_debug_exact_image_and_raw_rejection(self):
        import base64
        self.store.debug_config(True,24)
        c=Client(self.reply("BA12?XY"))
        self.assertIsNone(await self.call(c))
        rows=self.store.debug_list("a")
        self.assertEqual(len(rows),1)
        detail=self.store.debug_detail(rows[0]["id"])
        self.assertEqual(base64.b64decode(detail["image"]),b"jpeg")
        self.assertEqual(detail["meta"]["raw"],"BA12?XY")
        self.assertEqual(detail["meta"]["validation"],"partial_plate")
        self.assertEqual(detail["meta"]["cost"],32)
        self.assertEqual(detail["meta"]["model"],"gemma4:31b")
        self.assertNotIn("cloud-key",str(detail))
        self.assertIsNone(self.store.current("a")["plate"])

    async def test_debug_replay_is_metered_but_does_not_identify(self):
        self.store.debug_config(True,24)
        c=Client(self.reply())
        result=await recognize_role(c,self.store,run,self.cfg,self.sid,"a","2026-12-15","manual",b"jpeg","plate",False,{"source_record":"test"},True)
        self.assertEqual(result["parsed"],{"plate":"BA123XY"})
        self.assertEqual(self.store.debug_detail(result["id"])["meta"]["source_record"],"test")
        self.assertEqual(self.store.totals("2026-12-15")["month"],32)
        self.assertIsNone(self.store.current("a")["plate"])

    async def test_debug_disabled_and_secret_redacted(self):
        c=Client(self.reply("cloud-key"))
        await self.call(c)
        self.assertEqual(self.store.debug_list(),[])
        self.store.debug_config(True,24)
        await self.call(c)
        detail=self.store.debug_detail(self.store.debug_list()[0]["id"])
        self.assertEqual(detail["meta"]["raw"],"[REDACTED]")
        self.store.debug_config(False,24)
        self.assertEqual(self.store.debug_list(),[])
