import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT=Path(__file__).parents[1]
spec=importlib.util.spec_from_file_location("parking_vision",ROOT/"custom_components/skycom_ai_parking/vision.py")
vision=importlib.util.module_from_spec(spec);spec.loader.exec_module(vision)

class Fake(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200);self.end_headers();self.wfile.write(b"{}")
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path=="/broken":
            body=b'{"error":"Vehicle model is not installed"}';self.send_response(500)
        else:
            body=json.dumps({"present":True} if self.path=="/vehicle" else {"plate":"BA123XY","confidence":.97}).encode();self.send_response(200)
        self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*a):pass

class RemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(("127.0.0.1",0),Fake)
        threading.Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.url="http://127.0.0.1:%d"%cls.server.server_port
    @classmethod
    def tearDownClass(cls): cls.server.shutdown()
    def image(self):
        from PIL import Image
        return Image.new("RGB",(64,64))
    def test_remote_calls(self):
        v=vision.RemoteVision("/nonexistent",self.url)
        self.assertTrue(v.vehicle(self.image()))
        self.assertEqual(v.read_plate(self.image()),("BA123XY",.97))
        self.assertTrue(v.healthy())
    def test_service_error_is_runtime_error(self):
        v=vision.RemoteVision("/nonexistent",self.url)
        with self.assertRaisesRegex(RuntimeError,"not installed"): v._post("/broken",self.image())
    def test_unreachable(self):
        v=vision.RemoteVision("/nonexistent","http://127.0.0.1:1")
        with self.assertRaisesRegex(RuntimeError,"unreachable"): v.vehicle(self.image())
        self.assertFalse(v.healthy())
    def test_addon_vision_in_sync(self):
        self.assertEqual((ROOT/"addon/skycom_ai_parking_inference/vision.py").read_bytes(),(ROOT/"custom_components/skycom_ai_parking/vision.py").read_bytes())
