"""Minimal HTTP inference service for AI Parking (internal add-on network only).

POST /vehicle  body: JPEG  -> {"present": bool}
POST /plate    body: JPEG  -> {"plate": str|null, "confidence": float|null}
GET  /health               -> {"ok": true}
"""
import json
import base64
import math
import hmac
import os
import sys
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vision import Vision  # noqa: E402
from stream_buffer import streams_from_options, DecoderDiagnostics

VERSION = "0.5.2"
API_PROTOCOL = 1
MAX_BODY = 8 * 1024 * 1024
options_path=Path("/data/options.json")
options=json.loads(options_path.read_text()) if options_path.is_file() else {}
TOKEN=str(options.get("token") or os.environ.get("INFERENCE_TOKEN",""))
vision = Vision(os.environ.get("MODELS", "/models"), options.get("detector",os.environ.get("DETECTOR", "yolox_s.onnx")))
vision.threshold = float(options.get("threshold",os.environ.get("THRESHOLD", "0.45")))
vision.plate_tiling = bool(options.get("plate_tiling",False))
decoder=DecoderDiagnostics()
lock = threading.Lock()  # one inference at a time on small hosts
ready = threading.Event()
streams = {}


def image(data):
    from PIL import Image
    return Image.open(BytesIO(data)).convert("RGB")


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def authorized(self):
        if not TOKEN or hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+TOKEN):
            return True
        self.reply(401,{"error":"unauthorized"})
        return False

    def do_GET(self):
        if not self.authorized(): return
        if self.path == "/health":
            self.reply(200 if ready.is_set() else 503, {"ok": ready.is_set(),"version":VERSION,"protocol":API_PROTOCOL,
                "slug":socket.gethostname().replace("-","_"),"detector":vision.model,"streams":len(streams)})
        elif self.path=="/streams":
            if not TOKEN:return self.reply(403,{"error":"capture_requires_token"})
            self.reply(200,{"streams":[s.status() for s in streams.values()],"decoder":decoder.status(),"plate_tiling":vision.plate_tiling})
        else:
            self.reply(404, {"error": "not_found"})

    def capture(self, data):
        # Raw frames are never exposed via an unauthenticated endpoint.
        if not TOKEN: return self.reply(403,{"error":"capture_requires_token"})
        try:
            q=json.loads(data)
            stream=streams.get(q["stream"])
            if stream is None: return self.reply(404,{"error":"unknown_stream"})
            since,until=float(q["since"]),float(q["until"])
            limit=max(1,min(30,int(q["limit"])))
            if not all(math.isfinite(x) for x in (since,until)): raise ValueError()
            roi=q["roi"];masks=q["masks"]
            if len(masks)>30: raise ValueError()
            for poly in [roi,*masks]:
                if not 3<=len(poly)<=30: raise ValueError()
                if not all(len(pt)==2 and all(0<=float(v)<=1 for v in pt) for pt in poly):
                    raise ValueError()
            out=[];size=0
            for at,jpeg in stream.between(since,until,limit):
                image=vision.prepare(jpeg,roi,masks,q.get("crop",True))
                masked=vision.ocr_jpeg(image)
                if len(masked)>4*1024*1024: continue
                if size+len(masked)>12*1024*1024: break
                out.append({"at":at,"jpeg":base64.b64encode(masked).decode("ascii")})
                size+=len(masked)
            return self.reply(200,{"frames":out})
        except (ValueError,KeyError,TypeError):
            return self.reply(400,{"error":"invalid_capture_request"})

    def do_POST(self):
        if not self.authorized(): return
        if not ready.is_set(): return self.reply(503,{"error":"models_not_ready"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.reply(400,{"error":"invalid_length"})
        if not 0 < length <= MAX_BODY:
            return self.reply(413, {"error": "invalid_body"})
        data = self.rfile.read(length)
        if self.path=="/frames":
            return self.capture(data)
        try:
            with lock:
                if self.path == "/vehicle":
                    return self.reply(200, {"present": vision.vehicle(image(data))})
                if self.path == "/vehicle_details":
                    return self.reply(200, vision.vehicle_details(image(data)))
                if self.path == "/debug":
                    return self.reply(200, {"detections": vision.vehicle(image(data), debug=True)})
                if self.path == "/plate":
                    return self.reply(200, vision.read_plate_details(image(data)))
            self.reply(404, {"error": "not_found"})
        except Exception as exc:  # report, never crash the server
            self.reply(500, {"error": str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__})

    def log_message(self, *args):
        pass


def warmup():
    from PIL import Image
    blank = Image.new("RGB", (416, 416), (120, 120, 120))
    with lock:
        vision.vehicle(blank)
        vision.read_plate(blank)
    ready.set()
    print("models ready")


if __name__ == "__main__":
    if "--warmup" in sys.argv:
        warmup()
    else:
        warmup()
        streams=streams_from_options(options) if TOKEN else {}
        if options.get("streams") and not TOKEN:
            print("RTSP streams disabled: configure inference token")
        if streams:
            try:decoder.start()
            except OSError:print("Native decoder counters unavailable",flush=True)
        for stream in streams.values(): stream.start()
        print("AI Parking inference listening on :8099")
        ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
