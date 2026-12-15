# Arrival capture (0.3.0)

The parking ROI determines occupancy. Draw a separate OCR zone over the **private** approach/entrance where plates face the camera, with privacy masks applied to both. The OCR zone defaults to the parking ROI. Use an approach serving one parking space only; a multi-lane/multi-vehicle tracker is not implemented.

## Snapshot mode (backward compatible)

Each distinct camera observation contributes a masked full-resolution OCR crop to a RAM-only ring (30 s, 24 MiB, 160 frames maximum per space). Polling is still governed by the existing snapshot intervals; fast arrivals may be missed between snapshots. Do not increase snapshot API polling to 5 FPS. Configure the optional RTSP stream for faster evidence.

## RTSP capture (inference app 0.3.0)

In app configuration set a private random inference token (same token in AI Parking settings) and add a stream:

```yaml
streams:
  - name: parking
    url: rtsp://USER:PASSWORD@CAMERA_HOST:554/STREAM_PATH
    fps: 2
```

Use the main stream and match the framing to the snapshot camera used to draw ROI. Keep the token and URL local; never commit them. Choose the stream name in the parking-space editor. The app samples decoded frames at 2–5 FPS, independent of model inference. Up to 4 streams; each retains up to 30 seconds, 64 MiB or 160 frames, whichever limit is reached first. Raw frames live only in app memory, and the authenticated /frames endpoint applies requested privacy masks before returning crops. Streams are opt-in and disabled without a token. Frame rate depends on CPU, stream and network. Snapshot fallback is available and clears evidence on source changes. The integration uses fresh RTSP frame acquisition times, not camera-embedded PTS; keep the two hosts synchronized. No raw image is sent to OpenAI unless the user enables cloud analysis, and only masked/cropped evidence is used.

## Recognition and timing

Occupancy confirmation remains separate from OCR. The arrival task freezes earlier evidence (up to 10 seconds before the first positive observation, within the 30-second buffer) and can collect post-arrival evidence within 15 seconds of confirmation. New arrivals, gaps, recovery and replacements constrain the candidate window. Up to ten distinct local OCR frames per arrival task. Two agreeing high-confidence readings are required; conflicting strong readings are not guessed. Sharpness, illumination, plate pixel width, bounding-box aspect ratio and OCR confidence rank candidates. Aspect ratio is only a rough geometry proxy, not a measured angle. Low-confidence results guide selection and are not confirmed as plates. The selected plate crop retains original pixels before resizing for cloud; enhanced mode retains context for vehicle metadata. Maximum two automatic paid requests per arrival, with existing persistent budget limits. Cloud is not invoked periodically while parked.

## Notifications

The existing arrival event remains for backward compatibility. For push notifications, switch the automation to the example in [examples/arrival-notification.yaml](../examples/arrival-notification.yaml). The integration emits `skycom_ai_parking_arrival_ready` when recognition finishes or the 15-second deadline is reached after confirmation (best effort, not a delivery SLA), and `skycom_ai_parking_plate_identified` when a current session receives a later plate. Both carry a stable session tag. Companion App uses the same tag to replace the earlier notification. No notification target is selected automatically.

Payload timestamps are Unix seconds: arrival_at (first positive observation), confirmed_at, identified_at, capture_at (confirmation frame acquisition), photo_at (stored image acquisition), emitted_at. Old rows have null new timestamps; no invented history. The session-specific image URL is available only if photo saving is enabled, requires an authenticated HA administrator, and may cease to exist when retention purges the image. Verify attachment authentication on your phone; if unsupported omit the image field, do not publish private images to /local.

## Validation

Real RTSP capture, camera load, plate OCR accuracy, multi-vehicle scenarios and mobile delivery/attachment must still be field-tested. No direct changes to an existing HA automation or camera are performed by an integration update.
