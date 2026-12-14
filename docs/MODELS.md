# Model installation

HA OS: use the bundled Debian/glibc app `addon/skycom_ai_parking_inference`. It downloads YOLOX-S 640 (default) and YOLOX-Nano 416 from the official [YOLOX repository](https://github.com/Megvii-BaseDetection/YOLOX), verifies SHA-256, and caches FastALPR/FastPlateOCR models during the build. Detector and threshold are adjustable in app configuration. Use the high-resolution camera snapshot for OCR. Initial build requires internet; runtime is designed for local/offline use.

The integration attempts the Supervisor local hostname and hashes of the repository URL (including common URL variants). Override with `inference_url` if needed. Optional matching bearer token in app and AI Parking settings protects the service; blank token preserves compatibility with earlier local installations. Keep the port internal; use HTTPS for a trusted remote service across a network you do not control.

On a supported self-managed glibc Python environment, native inference can use fast-alpr and onnxruntime under HA's package constraints. Install the official Nano ONNX weights into `/config/.storage/skycom_ai_parking/models/yolox_nano.onnx`. Do not modify managed HA Core with pip.

The integration source does not bundle model binaries. Model licenses and dependency compatibility for redistribution still need review; initial download and caching do not imply permission to redistribute prebuilt model images.
