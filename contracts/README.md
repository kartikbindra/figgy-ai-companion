Version 1 contracts are defined by `services/inference/contracts.py` and mirrored in `apps/web/src/types.ts`. A comparison freezes prompt, strength, token budget, recipe identity, and runtime provenance. Events carry monotonically increasing IDs and full bounded job snapshots so reconnects cannot lose already generated text. Recipe exports contain settings only; replay exports separately contain the prompt and outputs. Neither imported file type can select a model path or execute code.

Version 2 contracts live in `services/inference/work.py`. A job contains immutable named legs, each with typed system/user/assistant messages, a steering strength, and a `recipe_id`. Common output limits and persona provenance are frozen at admission, including the selected activation recipe's coordinates and catalog hash. All jobs share the existing scheduler and runtime profile snapshot.

Unified API (JSON request bodies, same local origin, 32 KiB maximum):

Latency follow-up: generation metrics additionally include nullable `first_token_seconds`, `load_seconds`, `prompt_tokens`, `prompt_eval_seconds`, and `tokens_per_second`. Provider first-token timing covers its generation call; client HTTP/SSE time also includes admission and transport. Ollama runtime setup now stays `loading` until a real warmup succeeds, then exposes its total `load_seconds`. Readiness can fail on an actual loading/generation error rather than succeeding after model-list probing alone. See [voice latency](../docs/VOICE_LATENCY.md).

Memory/voice follow-up: `GET /api/v2/memories/status` returns `{counts, processed_turns, memory_enabled_turns, search}`. Memory rows now include `kind` (`fact`, `preference`, `episode`), `source_at`, `source_title`, `use_count`, and `last_used_at`. Schema 3 backfills completed historical turns with a processed-turn ledger. Job snapshots optionally include `memory_update` with `enabled`, `learned_count`, and `learned_ids`; terminal SSE and stored turns carry the same update. Voice is a browser feature and sends its reviewed transcript through the existing chat route, with no separate audio-upload endpoint. See [memory and voice](../docs/MEMORY_AND_VOICE.md).

| Method/path | Request | Response |
| --- | --- | --- |
| GET `/health` | — | API liveness and inference state separately |
| GET `/api/recipes` | — | `{recipes: [{id,name,description,components,source,note,evidence}]}`; components are `[layer,neuron,sign]` triples |
| GET `/api/v2/personas` | — | `{personas: [{id,name,description}]}` |
| POST `/api/v2/conversations` | `{title?: string}` | 201, conversation with `id`, `settings`, `turns` |
| GET `/api/v2/conversations` | — | `{conversations: [...]}` |
| GET `/api/v2/conversations/{id}` | — | Persisted conversation plus live turn snapshots |
| PUT `/api/v2/conversations/{id}/settings` | Complete settings object | Validated normalized settings for subsequent turns |
| POST `/api/v2/conversations/{id}/turns` | `{message: string}` plus `Idempotency-Key` header | 202, queued chat job; 409 for overlapping or conflicting retry |
| POST `/api/v2/experiments` | `{prompt, settings?, conditions?}` plus `Idempotency-Key` | 202, sequential experiment job |
| GET `/api/v2/jobs/{id}` | — | Job snapshot; 404 after retention or restart |
| GET `/api/v2/jobs/{id}/events` | Optional `after` query or `Last-Event-ID` | SSE `snapshot` events with full job and monotonic event IDs |
| DELETE `/api/v2/jobs/{id}` | — | Stop acknowledgement; ownership retained through cleanup |
| GET `/api/v2/memories` | — | `{memories: [...]}` for local profile |
| DELETE `/api/v2/memories/{id}` | — | `{deleted: true}` |
| GET `/api/v2/voice/options` | — | Microsoft Edge catalog as `{voices: [{id, name, locale, suggested_for}]}` |
| POST `/api/v2/voice/synthesize` | `{text, voice?, rate?, pitch?}` | MP3 bytes as `audio/mpeg` |
| GET `/api/v2/voice/local` | — | `{available, engine, model, voices: { [persona]: {id, name, locale, rate, available} }}` |
| POST `/api/v2/voice/local` | `{text, rate?, persona?}` | Local `audio/wav` using the named persona's Kokoro voice. Omitting `persona` selects Heart (`af_heart`). |

The Microsoft endpoint accepts up to 400 characters, a catalog voice ID, speed from 0.75 to 2.5, and integer pitch from −30 to +30 Hz. The defaults are Ryan (`en-GB-RyanNeural`), 1×, and 0 Hz. Text for this endpoint goes to Microsoft. The local endpoint uses Kokoro-82M on the CPU and accepts up to 4,000 characters with the same speed range. It returns 503 if the Kokoro runtime is not installed. Model or synthesis failures return 502. Both speech engines work independently of the chat model.

Settings fields: `persona` (one catalog ID), `fusion` (map of persona IDs to finite nonnegative weights with positive total, or empty), `intensity` (0–1), `mood` (boolean), `memory` (boolean), `strength` (0–1), `activation_recipe` (an ID from `/api/recipes`, default `qwen-persona-pair-v1`), and `max_tokens` (16–4096 for companion chat, default 2048; experiments retain 16–256, default 128). Defaults come from `Personality`. Fusion values are returned normalized.

The database version-2 migration upgrades existing companion output presets of 256 or less to 2048 once, preserving all turn records and other settings. Companion context reserves the actual output allowance plus template headroom. Ollama chat keeps the model resident for 15 minutes. A recognized CUDA load error before any output permits one CPU retry with the same checkpoint; metrics include a `recovery` message and subsequent companion turns retain CPU recovery for the server process. Partial output and experiments never trigger this fallback. Errors retain the Ollama error detail. See [reliability notes](../docs/CHAT_RELIABILITY.md).

Companion follow-up: settings also accept `preferences` (text, at most 600 characters, default empty) and `temperature` (finite number 0–1.2, default 0.65). New intensity defaults to 0.40; existing saved values are retained. Missing fields in old stored settings receive current defaults when read. Preference text applies to the conversation and can be overridden by a current user request. The persona catalog additionally exposes `behavior` text.

V2 work snapshots include immutable `generation` options (`temperature`, `top_p`, `context_window`); provenance additionally records effective decoding, persona version/hash, and context accounting. Chat uses sampled decoding unless temperature is zero. Experiments always freeze greedy options independently of chat settings and keep their previous input budget. Ollama advertises separate `companion_input_budget` and `companion_context_window` fields and an explicit `input_budget_unit`; its counts are conservative byte estimates rather than tokenizer counts. Transformers retains 768 input tokens. See [Figgy behavior](../docs/FIGGY_PERSONALITIES.md) for budgeting and examples.

Experiment conditions are two to four distinct names from `baseline`, `prompt`, `activation`, and `combined`; default is all four. Memory and history are always excluded from studio jobs in this release. Activation strength zero remains allowed as a recovery/control condition. Nonzero activation requests require an activation-capable provider. The existing v1 comparison route requires Transformers and accepts any allowlisted `recipe_id`; omission retains the original pair. `/api/recipe` retains its legacy single-pair response. Unknown recipe IDs are rejected; callers cannot supply arbitrary neuron coordinates.

Chat job outputs use `reply`; experiments use their condition names. Status transitions are `queued` → `running-{leg}` → `complete`, with `stopping` → `stopped` or `failed` as applicable. Persisted unfinished chat turns become `interrupted` on restart and retain their last checkpoint. Terminal chat retries with the same key return the saved result, including after job expiry/restart, without re-generating or re-learning facts. Experiment idempotency is bounded by in-memory job retention, as with v1 comparisons.

Errors use `{error: string}`: 400 invalid data/capabilities, 403 origin/host mismatch, 404 missing record, 409 turn/key conflict, 413 body limit, 415 content type, 429 queue/stream capacity, and 503 model unavailable. Setup/runtime and v1 comparison routes retain their original paths. The standalone Figgy `/v1/*` routes are not aliases; use the unified CLI or these explicit conversation-scoped routes.
