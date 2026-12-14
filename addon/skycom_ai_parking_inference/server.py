"""Minimal HTTP inference service for AI Parking (internal add-on network only).

POST /vehicle  body: JPEG  -> {"present": bool}
POST /plate    body: JPEG  -> {"plate": str|null, "confidence": float|null}
GET  /health               -> {"ok": true}
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vision import Vision  # noqa: E402

MAX_BODY = 8 * 1024 * 1024
vision = Vision(os.environ.get("MODELS", "/models"), os.environ.get("DETECTOR", "yolox_s.onnx"))
vision.threshold = float(os.environ.get("THRESHOLD", "0.45"))
lock = threading.Lock()  # one inference at a time on small hosts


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

    def do_GET(self):
        if self.path == "/health":
            self.reply(200, {"ok": True})
        else:
            self.reply(404, {"error": "not_found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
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
    vision.vehicle(blank)
    vision.read_plate(blank)
    print("models ready")


if __name__ == "__main__":
    if "--warmup" in sys.argv:
        warmup()
    else:
        threading.Thread(target=warmup, daemon=True).start()
        print("AI Parking inference listening on :8099")
        ThreadingHTTPServer(("0.0.0.0", 8099), Handler).serve_forever()
