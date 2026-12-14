# Model installation

The integration does not redistribute pretrained model weights. Obtain YOLOX-Nano 416 from the official [YOLOX repository](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime) and review weight licensing and integrity before installing at /config/.storage/skycom_ai_parking/models/yolox_nano.onnx. The adapter assumes the official raw 3549x85 ONNX output with grid/stride decoding.

ANPR uses [FastALPR](https://github.com/ankandrew/fast-alpr) and [FastPlateOCR](https://github.com/ankandrew/fast-plate-ocr). The selected model is cct-s-v2-global-model. Model downloads and runtime compatibility require an initial online installation. No weight license or checksum has been verified for redistribution. Do not substitute unknown models without reviewing their licenses and output format.

## HA OS compatibility (0.1.1)

Official onnxruntime 1.24.4 Linux wheels target glibc, not musl. HA OS Core normally uses Alpine/musl. FastALPR also depends on native OpenCV. These packages are no longer installed automatically by the integration. On a supported self-managed glibc Python environment, install fast-alpr[onnx]==0.4.0 and onnxruntime==1.24.4 in the same environment as HA, subject to HA's package constraints. Do not install packages into the managed HA OS Core container manually. A separate local inference service is necessary if the native runtime is not available; the service is not yet included in this hotfix.

## Inference add-on (HA OS)

On Home Assistant OS, install the bundled add-on from `addon/skycom_ai_parking_inference` (add this repository as an app/add-on repository, or copy the folder to `/local_apps`). It builds on Debian/glibc, installs pinned onnxruntime/FastALPR wheels, downloads YOLOX-Nano from the official Megvii release (SHA-256 pinned) and caches the FastALPR models at build time. When onnxruntime is not importable inside HA Core, the integration automatically calls `http://local-skycom-ai-parking-inference:8099`; set the `inference_url` option to use another host.
