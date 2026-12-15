# HA base images are Alpine/musl; onnxruntime and OpenCV wheels need glibc.
FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    MODELS=/models HF_HOME=/models/cache XDG_CACHE_HOME=/models/cache

RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 libglib2.0-0 ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

RUN pip install \
      "fast-alpr[onnx]==0.4.0" \
      "onnxruntime==1.29.0" \
      "opencv-python-headless==5.0.0.93" \
      "numpy==2.5.3" \
      "pillow==13.0.0"

# YOLOX-Nano 416 and YOLOX-S 640 (Apache-2.0), official Megvii release; pinned by checksum.
# YOLOX-S is the default: Nano is too weak for wide-angle / top-down parking views.
ARG YOLOX=https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0
RUN mkdir -p /models \
 && curl -fsSL -o /models/yolox_nano.onnx $YOLOX/yolox_nano.onnx \
 && curl -fsSL -o /models/yolox_s.onnx $YOLOX/yolox_s.onnx \
 && printf '%s\n' \
      "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d  /models/yolox_nano.onnx" \
      "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063  /models/yolox_s.onnx" \
    | sha256sum -c -

WORKDIR /app
COPY vision.py server.py stream_buffer.py /app/

# Download and cache the FastALPR models at build time so the add-on starts offline.
RUN python -I /app/server.py --warmup

EXPOSE 8099
CMD ["python", "-I", "/app/server.py"]
