# Architecture

A single HA config entry owns a hub with per-space workers and a shared vision engine, SQLite store, and cloud concurrency lock. Camera snapshots are masked before inference and cloud transmission. External detection entities only wake workers. Occupancy confirmation requires three different observations and time debounce. A unique partial index enforces one open session per space. No recurring cloud inference is scheduled by the occupied state.

Cloud calls reserve micro-USD in SQLite before sending. On crash, reserved requests become unknown_outcome; reservations are retained. The budget is an estimate based on configurable token prices, not a provider-enforced hard spending limit. Cloud consensus is only accepted after two matching independent frames, never from a single response. Local ANPR takes precedence.

The admin panel uses a namespaced HA WebSocket command and the HA session. Camera and history photos are not exposed in a public static directory. The only public integration asset is JS. SQLite retention does not affect HA Recorder or backups.

The current implementation uses config-entry options rather than subentries. The panel and card are native Web Components. Further details and known limitations: VALIDATION.md.
