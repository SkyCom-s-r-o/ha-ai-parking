# Example dashboards

## AI Parking — Home Assistant Sections (SK)

[`ai-parking-dashboard.yaml`](ai-parking-dashboard.yaml) is an anonymized example contributed from a real installation. It contains three views: overview (live camera and occupancy), history (logbook and graphs), and debug/monitoring (camera, AI usage, inference app and diagnostics). It uses standard Home Assistant cards; no custom card dependencies.

### Installation / Inštalácia

1. Create a separate dashboard in Settings → Dashboards.
2. Open the dashboard, enter edit mode and open the raw configuration editor.
3. Paste the YAML from the example.
4. Replace all placeholder entity IDs with the actual IDs from Settings → Devices & services → Entities (or Developer tools → States). IDs can differ by parking-space name, language and entity registry settings. Save.

| Example ID or prefix | Replace with |
| --- | --- |
| `camera.example_parking_live` | Live camera entity |
| `camera.example_parking_snapshot` | High-resolution snapshot camera used for AI |
| `sensor.example_parking_*` | AI Parking sensors for your parking space |
| `binary_sensor.example_parking_camera_available`, `binary_sensor.example_parking_occupied` | AI Parking binary sensors |
| `switch.example_parking_monitor_enabled` | Monitoring switch |
| `button.example_parking_*` | Analyze now / refresh occupancy buttons |
| `image.example_parking_*` | Arrival/departure images (if photo storage is enabled) |
| `event.example_parking_parking_activity` | Parking activity event |
| `binary_sensor.example_parking_motion`, `binary_sensor.example_parking_vehicle` | Optional camera motion / vehicle detection entities |
| `binary_sensor.skycom_ai_parking_inference_running`, `sensor.skycom_ai_parking_inference_*_percent` | Supervisor app monitoring entities, if enabled |
| `update.ai_parking_by_skycom`, `update.skycom_ai_parking_inference_update` | Integration/app update entities, if available |

Remove cards or graph series for optional entities that are not available. Version 0.2.1 exposes `error`, `camera`, `camera_available`, `enabled`, `inference` (local/remote), `last_frame_change` (UTC ISO timestamp or null), and `last_event` (event type or null) on the Status sensor. Missing values are shown as dashes. These attributes are part of HA entity state; consider excluding the status sensor from Recorder if frequent frame-change timestamps cause unwanted history growth. The complete parking session history is in the AI Parking panel, not the HA logbook. HA Recorder has its own retention policy; review access to camera images, plates and history.

**SK:** Vytvor nový dashboard, otvor editor surovej konfigurácie a vlož YAML. Nahraď všetky ukážkové entity vlastnými identifikátormi (aj v Jinja šablónach). Voliteľné karty bez dostupnej entity odstráň. Fotografie vyžadujú zapnuté ukladanie. Diagnostické atribúty sú dostupné od 0.2.1. Ukážka neobsahuje skutočné EČV, zábery, údaje o návštevách ani adresy kamier.

This is a configurable example, not an automatically installed dashboard.

## JSON / generator

[`dashboard.json`](dashboard.json) is equivalent to the YAML example. The YAML is the canonical source. To regenerate JSON, install PyYAML (`python -m pip install PyYAML`) and run `python examples/dashboard_generator.py > examples/dashboard.json` from the repository root. You can also pass your own YAML path to the generator. Keep personal entity IDs in your local copy only.
