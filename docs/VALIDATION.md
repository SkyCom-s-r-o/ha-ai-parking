# Validation and known limitations

Before publishing a stable release:
- Run real HA OS tests on amd64/aarch64, validate pinned ML packages and actual model output.
- Verify ROI membership beyond bounding crop; robust replacement and occlusion handling, exposure/IR and frozen frame detection; benchmark on real cameras.
- Verify all HA entity and panel APIs and permissions. Admin-only panel currently; sensitive entities may still be recorded by HA Recorder. Exclude them separately or remove access, and consider backups.
- Cloud fallback can store plate text only when two distinct arrival frames agree; this is marked cloud_consensus, not calibrated confidence. Optional departure confirmation is not implemented. Verify the asynchronous retry and model pricing with mocked and real requests.
- Configuration currently uses one config entry with options-backed parking spaces rather than native subentries. No model installer, automatic Lovelace resource registration, or UI deletion of a space yet.
- Native JavaScript web components instead of proposed Lit/TypeScript build. Partial SK translation; basic statistics on latest 100 sessions. No live stream, subscriptions, full diagnostic suite or full action set yet.
- Test budget estimates against actual model pricing and tokenization. A reserved estimate cannot guarantee exact provider billing. Cloud mode has no local OCR fallback by design. No cloud requests during steady parking.
- Cloud processing uses store=false; provider retention policies still apply. No external lookup by plate.
- Test retention, crash consistency, photo orphan cleanup, reload cancellation, and unauthorized access.
- Do not represent CI core unit tests or syntax checks as a complete HA installation test.

- 0.1.1: HA configuration and UI are decoupled from native dependencies. On HA OS without compatible ONNX/OpenCV packages, monitoring remains unknown and ANPR is unavailable. A separate local inference runtime is still required. This is an installation hotfix, not a complete HA OS inference solution.
