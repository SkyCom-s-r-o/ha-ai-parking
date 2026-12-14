"""Minimal HTTP inference service for AI Parking (internal add-on network only).

POST /vehicle  body: JPEG  -> {"present": bool}
POST /plate    body: JPEG  -> {"plate": str|null, "confidence": float|null}
GET  /health               -> {"ok": true}
"""
import json
import hmac
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vision import Vision  # noqa: E402

MAX_BODY = 8 * 1024 * 1024
options_path=Path("/data/options.json")
options=json.loads(options_path.read_text()) if options_path.is_file() else {}
TOKEN=str(options.get("token") or os.environ.get("INFERENCE_TOKEN",""))
vision = Vision(os.environ.get("MODELS", "/models"), options.get("detector",os.environ.get("DETECTOR", "yolox_s.onnx")))
vision.threshold = float(options.get("threshold",os.environ.get("THRESHOLD", "0.45")))
lock = threading.Lock()  # one inference at a time on small hosts
ready = threading.Event()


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
            self.reply(200 if ready.is_set() else 503, {"ok": ready.is_set()})
        else:
            self.reply(404, {"error": "not_found"})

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
        try:
            with lock:
                if self.path == "/vehicle":
                    return self.reply(200, {"present": vision.vehicle(image(data))})
                if self.path == "/debug":
                    return self.reply(200, {"detections": vision.vehicle(image(data), debug=True)})
                if self.path == "/plate":
                    plate, confidence = vision.read_plate(image(data))
                    return self.reply(200, {"plate": plate, "confidence": confidence})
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
        print("AI Parking inference listening on :8099")
        ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
