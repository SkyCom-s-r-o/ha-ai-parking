# Changelog

## 0.5.2 (OCR Pipeline Fix)

- Use the dedicated masked OCR zone for manual and periodic local OCR as well as arrival recognition; keep independent occupancy/vehicle frames. Freeze the arrival vehicle candidates across OCR work.
- Configurable per-camera/inherited plate padding (30% per side by default), optional Lanczos enlargement to 600 px width, 95-quality OCR JPEGs and conservative normalization of common spaced/hyphenated plate formats. Independent confirmation and cloud budgets are unchanged.
- Opt-in local tiled plate detection for wide OCR zones; overlapping tiles remain one frame, ambiguous detections stay unknown.
- Show RTSP RAM frame count and process-wide native decoder message counters, with timestamps and without raw RTSP stderr.
- Clear guidance for stale local add-on sources and 20-minute local-install version confirmation allowance.

## 0.5.1 (AI Debug Lab)

- Opt-in admin-only diagnostic journal with exact masked request image, prompt, raw model output, parsed result, validation reason, tokens, latency and estimated cost.
- Masked local OCR and vehicle detection frames with bounding boxes; decisions for missing crop, evidence, provider and budget. Existing strict plate parser and confirmation rules remain unchanged.
- Replay split requests using configured primary or fallback provider; manual tests are metered and never modify parking sessions. Export one record as JSON with base64 image.
- Default 24-hour retention, configurable 1–168 hours; 200 records / 32 MiB logical payload bound, clear on disable. Diagnostic data may remain in HA backups.
- Timestamped RTSP connection/read events, actual decoded resolution and counters; preserve recent frames across short reconnects. OpenCV can conceal decoder errors, so read failure counters are not decoder-error counts.

## 0.5.0 (unified lifecycle)

- System & updates panel with Slovak/English guide, version discovery, entity selection, health check, coordinated update, explicit HA restart, recovery and persistent operation journal.
- Full Supervisor backup before updating; monitoring paused and observations drained; inference app first, authenticated health/version/identity check, integration second, post-restart verification.
- Optional automatic staging (disabled by default), only when enabled parking spaces are empty and both components advertise the same stable version. HA restart remains manual.
- Matched release versions and synchronized package checks. No direct Supervisor API/token access, automatic rollback or unsupported local-file replacement.

## 0.4.0 (multi-provider AI)

- Optional split vehicle classification and plate transcription via OpenAI, Ollama Cloud or a trusted Ollama Local server; Gemma 4 defaults for the split strategy. Legacy OpenAI and local-only mode remain unchanged by default.
- Global AI settings and inherited per-camera profiles with independent models, prices and optional secondary provider; shared write-only credentials and budget.
- Masked YOLOX vehicle crops and tight FastALPR plate crops; no full-frame fallback for split recognition. Independent evidence is required before accepting an AI-read plate. Conflicting reads stay unknown.
- Persistent shared two-call automatic arrival limit across providers/tasks; prioritize plate confirmation over vehicle enrichment. No periodic AI while parked.
- Additive usage migration with provider, model, task, tokens, estimated cost, latency and parseable response count. Inference app v0.4.0 adds vehicle bounding boxes.

## 0.3.0 (arrival evidence)

- RAM-only 30-second bounded capture history, separate occupancy/OCR polygons, optional authenticated RTSP capture in the inference app (2–5 sampled frames/s). Existing snapshot mode remains supported.
- Session-bound arrival OCR across up to ten distinct candidates, pre-arrival and post-arrival evidence, plate bounding-box quality scoring and cropped cloud fallback; no scheduled GPT calls while parked.
- Additive SQLite timing migration and arrival photo selection; authenticated session-specific photo endpoint.
- New arrival_ready and plate_identified events for notification automations with a stable per-session notification tag; retain legacy arrival events.
- Capture, confirmation, identification and image timing diagnostics; example notification automation.

## 0.2.1 (status diagnostics)

- Expose seven diagnostic attributes on the Status sensor: error, camera, camera_available, enabled, inference, last_frame_change, last_event. Report inference mode (`local` or `remote`) rather than exposing the configured service URL in entity state.
- Keep the anonymized YAML dashboard and provide equivalent JSON plus a generator. No database or inference app changes.

## 0.2.0 (inference add-on)

- Support local and repository-derived Supervisor addresses, configurable snapshot intervals and optional bearer authentication. Add readiness gating, no redirects/proxies for local HTTP client, UI settings, architecture build checks and documentation.

- New Home Assistant add-on `addon/skycom_ai_parking_inference` (Debian/glibc) that runs YOLOX-Nano vehicle detection and FastALPR plate OCR over an internal HTTP API. HA OS Core (Alpine/musl) cannot load onnxruntime/OpenCV wheels, so the integration now uses the add-on automatically when the native runtime is missing (`inference_url` option overrides the address).
- `Camera available` now reflects only whether a snapshot was fetched; inference failures are reported in the space error/status instead of marking the camera offline.
- Failed inference retries back off to 30 s.
- The add-on defaults to YOLOX-S 640 (`DETECTOR`/`THRESHOLD` env override); YOLOX-Nano scored a parked car at only ~0.3 on a wide-angle top-down view, YOLOX-S at 0.80. Model input size is read from the ONNX file. `POST /debug` returns the top vehicle detections.
- For plate OCR use the camera's main-stream snapshot entity (e.g. Reolink "Snapshots clear"); sub-stream frames are too small for FastALPR.

## 0.1.2 (branding)

Add local Home Assistant brand icons at 256px and 512px.

## 0.1.1 (installation hotfix)

Remove mandatory native ML wheels from HA's config-flow requirements, delay runtime imports until setup, use HA-compatible validation and expose inference failures without closing sessions. Native ML is still required for local camera inference; a separate service is needed on unsupported platforms.

## 0.1.0 (development)

Initial state machine, local detection and OCR adapters, OpenAI provider, HA panel, entities and SQLite history. Not yet production validated.
