# Model installation

The integration does not redistribute pretrained model weights. Obtain YOLOX-Nano 416 from the official [YOLOX repository](https://github.com/Megvii-BaseDetection/YOLOX/tree/main/demo/ONNXRuntime) and review weight licensing and integrity before installing at /config/.storage/skycom_ai_parking/models/yolox_nano.onnx. The adapter assumes the official raw 3549x85 ONNX output with grid/stride decoding.

ANPR uses [FastALPR](https://github.com/ankandrew/fast-alpr) and [FastPlateOCR](https://github.com/ankandrew/fast-plate-ocr). The selected model is cct-s-v2-global-model. Model downloads and runtime compatibility require an initial online installation. No weight license or checksum has been verified for redistribution. Do not substitute unknown models without reviewing their licenses and output format.
