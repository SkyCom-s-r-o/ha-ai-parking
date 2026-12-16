# Changelog

## 0.5.2

- Optional plate_tiling setting: bounded overlapping tiles after an unsuccessful direct detection, preserving full OCR ROI coordinates and rejecting ambiguity.
- Higher quality RTSP and OCR JPEG capture; process-wide native stderr counts for macroblock, CABAC and NAL messages with timestamps. No raw native stderr or RTSP credentials are retained.

## 0.5.1

- Authenticated stream status endpoint with resolution, read failures, reconnect history and UTC timestamps. Preserve recent capture history across reconnects; no RTSP URLs in status.

## 0.5.0

- Report running inference version, API protocol, Supervisor app identity, detector and stream count via the existing health endpoint.
- Compatible with AI Parking System & updates panel and coordinated release workflow.
- Preserve existing RTSP configuration, token and local inference API.

## 0.4.0

- Single-vehicle bounding box endpoint for masked vehicle crops.

## 0.3.0

- Bounded RTSP capture history and local plate bounding boxes.
