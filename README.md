# AI Parking by SkyCom

Experimental local-first parking monitoring for Home Assistant, v0.5.1. [Slovensky](README.sk.md).

## Installation on HA OS

1. Add this repository as a custom integration in HACS/Marketplace and download the main branch (or extract the CI ZIP into `/config/custom_components/skycom_ai_parking/`).
2. In Settings > Apps (Add-ons) > App store > Repositories add `https://github.com/SkyCom-s-r-o/ha-ai-parking`. Install and start **SkyCom AI Parking Inference**. Initial build requires internet for pinned packages and models. Enable start on boot.
3. Restart HA and add AI Parking by SkyCom under Devices & services. Open the administrator-only AI Parking sidebar panel.
4. Choose the camera's high-resolution snapshot entity, set the parking ROI and privacy masks, save to enable monitoring. Set the optional trigger sensor if available.
5. The integration automatically tries the local and repository-based Supervisor hostnames when native ML is unavailable. For another trusted instance, set `inference_url` in AI Parking settings. A matching optional inference token can be configured in both the app and integration; do not expose port 8099 to the internet or publish it to the LAN.
6. Set monitoring intervals in settings; defaults: 3 s when empty without trigger, 15 s with trigger, 15 s occupied, 2 s pending confirmation. Increase intervals if the camera is overloaded.
7. For the optional Lovelace card add `/skycom_ai_parking_static/parking.js` as a JavaScript module resource and choose AI Parking by SkyCom.

On a self-managed glibc Python environment native inference remains possible; see [models](docs/MODELS.md). Do not install native wheels manually into managed HA Core.

## Behaviour and privacy

Vehicle sensor transitions only wake local observation; they never close a session. Three distinct observations with debounce confirm transitions. SQLite preserves open sessions and paid-call reservations. The cloud is never polled in steady occupied state. Local mode is default; external AI is opt-in. Photos default off; ROI and masks are applied before cloud or inference requests. History defaults to 90 days, photos to 30. The panel and history API are admin-only. Local inference needs no OpenAI subscription.

## Status

Initial real-camera detection of a vehicle and an empty space was reported on one HA OS installation with YOLOX-S. Real plate recognition and full parking lifecycle are not yet independently verified. See [validation and limitations](docs/VALIDATION.md). Development build, not a production release.

## Example dashboard

See the [anonymized three-view Home Assistant dashboard](examples/README.md) (SK) for live view, history and diagnostics.

## Arrival capture

See [arrival capture and RTSP configuration](docs/ARRIVAL_CAPTURE.md) and the [notification example](examples/arrival-notification.yaml).

## AI providers

[Configuration, privacy, limits and pricing](docs/AI_PROVIDERS.md). Update the inference app to v0.4.0 to enable vehicle bounding boxes. Existing installations retain their current strategy until you opt in to Split.

## Unified lifecycle

Open **AI Parking → System** for the bilingual installation, update and recovery guide. Both components must first be installed as a matching v0.5.0 (or newer) pair. See [coordinated updates](docs/UNIFIED_UPDATES.md).

## AI Debug Lab

Enable the opt-in diagnostic journal in **AI Debug Lab**, then use Analyze on a parked vehicle. See [debug guide](docs/DEBUG_LAB.md).
