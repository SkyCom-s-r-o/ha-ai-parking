# AI Parking by SkyCom

Experimental local-first Home Assistant integration (0.1.1). The UI and configuration no longer require ONNX or FastALPR to be installed into HA Core. Missing inference support leaves monitoring in unknown state rather than preventing configuration.

Local-first parking session monitoring for Home Assistant. Development build, not a validated production release.

## Installation
1. Add this repository as a custom integration in HACS/Marketplace, or obtain the ZIP from CI and extract its contents into `/config/custom_components/skycom_ai_parking/`.
2. Restart Home Assistant and add **AI Parking by SkyCom** from Settings > Devices & services.
3. Before enabling monitoring, install the official YOLOX-Nano 416 ONNX weights into `/config/.storage/skycom_ai_parking/models/yolox_nano.onnx`. See [model notes](docs/MODELS.md). Do not use untrusted weights.
4. Open **AI Parking** in the sidebar (administrator only). Edit the camera's parking polygon and privacy masks, then save to enable monitoring. Initial monitoring is disabled until the zone is saved. Add further spaces from the same panel.
5. Local mode is default. FastALPR may download its models on first use; thereafter local inference should work offline if cached. Cloud mode requires explicit opt-in and your own API key.
6. For the optional card add a dashboard resource `/skycom_ai_parking_static/parking.js` as JavaScript module in dashboard settings and choose AI Parking by SkyCom. No YAML necessary.

## Behaviour
Vehicle sensor transitions only wake local observation; they never close a session. Three distinct observations with debounce confirm transitions. SQLite preserves open sessions and paid-call reservations. The cloud is never polled in steady occupied state. Photos default off; ROI and masks are applied before cloud calls. The panel and history API are admin-only in this build.

## Status / limitations
This is an experimental v0.1.0 implementation, not a field-tested release. A real HA installation, dependency compatibility, model inference, privacy masks, permissions and camera reliability must be verified before use. Cloud plate text requires matching readings from two different images and is labelled cloud_consensus (not guaranteed correct); optional departure fallback is not yet wired. Some requested statistics, translations, native subentries, subscriptions and diagnostics remain incomplete. See docs/VALIDATION.md.
