# Changelog

## 0.1.2 (branding)

Add local Home Assistant brand icons at 256px and 512px.

## 0.1.1 (installation hotfix)

Remove mandatory native ML wheels from HA's config-flow requirements, delay runtime imports until setup, use HA-compatible validation and expose inference failures without closing sessions. Native ML is still required for local camera inference; a separate service is needed on unsupported platforms.

## 0.1.0 (development)

Initial state machine, local detection and OCR adapters, OpenAI provider, HA panel, entities and SQLite history. Not yet production validated.
