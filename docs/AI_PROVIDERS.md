# AI Parking 0.4.0 — global and camera AI configuration

## Setup / Nastavenie

1. Update both the integration and SkyCom AI Parking Inference app to 0.4.0. Restart HA. Keep your existing database, ROI, masks, stream and inference token. The app's new `/vehicle_details` endpoint supplies bounding boxes.
2. Open **AI Parking → AI a náklady / AI**. The default is backward compatible: local mode and/or your existing combined OpenAI strategy. To opt in to the new pipeline choose **Enhanced** and **Separate plate and vehicle / Oddelená EČV a vozidlo**.
3. Choose `Ollama Cloud` for both vehicle and plate; use direct cloud API model `gemma4:31b` (CLI alias `gemma4:cloud` is mapped). Enter an API key from https://ollama.com/settings/keys. No local Ollama installation is required. The model name and price fields are editable.
4. Save global settings. Alternatively set the provider to OpenAI (existing API key) or Ollama Local (trusted LAN server URL and optional token). For Local specify an installed vision model, not a cloud tag. Local mode means built-in FastALPR only; choose Eco/Enhanced with Ollama Local provider for additional local model inference. Use a server configured to prevent cloud forwarding; custom aliases can hide remote models.
5. For camera-specific behavior, open **Parking spaces → Edit → AI settings**. Select override global defaults to edit the AI profile; uncheck it to inherit all global AI values. Keys, connection origins, daily/monthly limits and local capture settings remain global (each space still has its own ROI/stream/trigger/masks).
6. Use **Analyze** for a currently parked vehicle if you want to test immediately. Automatic processing runs on the next arrival. Do not repeatedly press Analyze unless you intend to use extra credits.

## Behavior

- FastALPR runs first, even in Split Cloud mode; Eco only falls back for plate identification. Enhanced/Cloud fill missing vehicle attributes. Legacy retains existing mode semantics.
- Vehicle classification uses a detected single vehicle crop inside the masked parking ROI. Multiple distinct detections or an unavailable bounding-box endpoint skip vehicle classification.
- Plate fallback uses only actual locally detected plate crops, independent frames, and a short plain-text prompt. Invalid/partial text or disagreements stay unknown. A matching strong local read from another frame or two matching independent AI reads are necessary to confirm. The optional fallback provider may supply corroboration or replace an unavailable provider; it does not bypass evidence checks. Disabled roles stay disabled.
- At most two automatic AI requests per arrival/replacement session, shared across all tasks and providers; when plate confirmation uses both, vehicle classification is skipped. Manual analyses are separately requested and still subject to global spend limits. No periodic cloud calls during occupancy. Automatic departure AI is not introduced in this version.
- Existing sessions, manual corrections and known vehicle fields are preserved. Responses arriving after a session or profile changes cannot update the active vehicle. No API credentials are returned by the admin UI.
- Crops are masked before provider calls; no image is sent when required object detection is missing in Split. The local inference app remains local; enabling a cloud provider sends cropped imagery to that provider. Local server administrators must ensure that their selected model does not forward data to cloud.

## Pricing / Náklady

The global daily/monthly limits apply to all cloud calls. The usage table groups by camera, provider, model and task with calls, token counts, mean latency, parseable responses and estimated USD. Valid means the response passed parsing, not that it was verified accurate. Local model API cost is zero, excluding electricity. Cloud token prices are user-configured USD per million; initial split defaults are illustrative Gemma rates 0.14 input/0.40 output. Verify the current price at https://ollama.com/pricing and change rates when switching models. Reservations use conservative token assumptions; actual usage may exceed these assumptions. Missing token counts or uncertain failures retain the reserved amount. Charges, taxes and subscription fees may differ.

Ollama Cloud API: https://docs.ollama.com/cloud ; images and token counters: https://docs.ollama.com/api/chat. Cloud structured-output support is not assumed; vehicle JSON and plate text are validated locally.

## Validation

Synthetic offline tests cover provider payloads, no redirects, profile inheritance, invalid responses, crop boundaries, local costs and shared budgets. The physical camera, automatic crop accuracy and real cloud API credentials must still be verified on the user's own installation. Repeated correct readings from one image are not evidence of population-wide accuracy.
