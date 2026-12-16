import importlib.util
import sys
import unittest
from io import BytesIO
from pathlib import Path
from PIL import Image, ImageDraw

ROOT=Path(__file__).parents[1]
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module
    spec.loader.exec_module(module)
    return module
cap=load("parking_capture",ROOT/"custom_components/skycom_ai_parking/capture.py")
stream=load("parking_stream",ROOT/"addon/skycom_ai_parking_inference/stream_buffer.py")
vision=load("parking_vision_capture",ROOT/"custom_components/skycom_ai_parking/vision.py")

class CaptureTests(unittest.TestCase):
    def item(self,at,i,quality=0):
        return cap.Frame(at,bytes([i])*4,str(i),quality)
    def test_ring_time_and_memory_bound(self):
        b=cap.Buffer(seconds=30,max_bytes=12,max_frames=3)
        for i in range(10):b.append(self.item(i,i))
        self.assertEqual([x.at for x in b.frames],[7,8,9])
        self.assertLessEqual(b.bytes,12)
        b.append(self.item(40,11))
        self.assertEqual([x.at for x in b.frames],[40])
        b.clear();self.assertEqual(b.bytes,0)
    def test_distinct_and_window(self):
        f=[self.item(i,i,i/20) for i in range(20)]
        chosen=cap.candidates(f+[f[10]],3,18,10)
        self.assertEqual(len(chosen),10)
        self.assertEqual(len({x.digest for x in chosen}),10)
        self.assertTrue(all(3<=x.at<=18 for x in chosen))
        self.assertTrue(any(x.at<7 for x in chosen))
        self.assertEqual(cap.candidates(f,0,20,0),[])
    def test_crop_and_privacy(self):
        src=Image.new("RGB",(640,360),"white")
        ImageDraw.Draw(src).rectangle((220,150,420,210),fill="black")
        b=BytesIO();src.save(b,format="JPEG")
        v=vision.Vision("/tmp")
        masked=v.prepare(b.getvalue(),[[0,0],[1,0],[1,1],[0,1]],[[[0,0],[.1,0],[.1,.1],[0,.1]]],False)
        self.assertEqual(masked.size,src.size)
        self.assertEqual(masked.getpixel((5,5)),(0,0,0))
        item=cap.frame(1,v.jpeg(masked))
        detail={"bbox":[220,150,420,210],"confidence":.97}
        cropped=Image.open(BytesIO(cap.cloud_crop(item,detail)))
        self.assertLess(cropped.width,src.width)
        self.assertGreater(cap.plate_quality(item,detail),0)
    def test_stream_temporal_sampling(self):
        import time
        s=stream.Stream("parking","rtsp://example.invalid/test",2)
        now=time.time()
        for i in range(20):s.append(now-20+i,b"jpeg")
        data=s.between(now-30,now,5)
        self.assertEqual(len(data),5)
        self.assertEqual(data[0][0],now-20)
        self.assertEqual(data[-1][0],now-1)
        self.assertEqual(s.between(now-30,now,1)[0][0],now-1)

    def test_stream_diagnostic_counters_no_url(self):
        import time
        s=stream.Stream("parking","rtsp://user:secret@example.invalid/test",2)
        s.event("connected")
        s.append(time.time(),b"jpeg")
        s.event("read_failed")
        self.assertFalse(s.status()["connected"])
        self.assertEqual(s.status()["read_errors"],1)
        self.assertEqual(s.status()["connections"],1)
        self.assertEqual(s.status()["buffer_frames"],1)
        self.assertNotIn("secret",str(s.status()))

    def test_tiled_plate_bbox_and_ambiguity(self):
        image=Image.new("RGB",(1000,400))
        v=vision.Vision("/tmp")
        empty={"plate":None,"confidence":None,"bbox":None,"ambiguous":False}
        calls=[]
        results=[empty,{"plate":"BA123XY","confidence":.95,"bbox":[420,100,520,130],"ambiguous":False},
                      {"plate":"BA123XY","confidence":.96,"bbox":[20,100,120,130],"ambiguous":False}]
        def read(im):
            calls.append(im.size)
            return dict(results[len(calls)-1])
        v._read_plate_once=read
        self.assertEqual(v.read_plate_details(image)["method"],"direct")
        self.assertEqual(len(calls),1)
        calls.clear();v.plate_tiling=True
        d=v.read_plate_details(image)
        self.assertEqual(d["bbox"],[420,100,520,130])
        self.assertEqual(d["plate"],"BA123XY")
        self.assertEqual(d["method"],"tiled")
        self.assertEqual(len(calls),3)
        calls.clear();results[2]={**results[2],"plate":"TT456XY"}
        self.assertTrue(v.read_plate_details(image)["ambiguous"])
        calls.clear();results[2]={**results[2],"bbox":[300,100,400,130],"plate":"BA123XY"}
        self.assertTrue(v.read_plate_details(image)["ambiguous"])

    def test_decoder_classification_and_privacy(self):
        d=stream.DecoderDiagnostics()
        for line in (b"error while decoding MB 15 3",b"cabac decode of qscale diff failed",b"Error splitting the input into NAL units",b"rtsp://user:private@example.invalid"):
            d.record(line)
        s=d.status()
        self.assertEqual(s["counts"],{"macroblock":1,"cabac":1,"nal":1,"other":1})
        self.assertEqual(s["scope"],"process")
        self.assertEqual(set(s["last_at"]),set(s["counts"]))
        self.assertNotIn("private",str(s))

    def test_native_stderr_counter_in_subprocess(self):
        import subprocess
        code="""import os,sys,time,json
sys.path.insert(0,sys.argv[1])
from stream_buffer import DecoderDiagnostics
d=DecoderDiagnostics();d.start()
os.write(2,b'error while decoding MB 2 3\\n')
os.write(2,b'cabac failed rtsp://user:private@example.invalid\\n')
deadline=time.monotonic()+3
while sum(d.status()['counts'].values())<2 and time.monotonic()<deadline:time.sleep(.02)
print(json.dumps(d.status()),flush=True)
"""
        result=subprocess.run([sys.executable,"-c",code,str(ROOT/"addon/skycom_ai_parking_inference")],capture_output=True,text=True,timeout=10,check=True)
        import json
        self.assertEqual(json.loads(result.stdout)["counts"]["macroblock"],1)
        self.assertEqual(json.loads(result.stdout)["counts"]["cabac"],1)
        self.assertNotIn("private",result.stderr)
