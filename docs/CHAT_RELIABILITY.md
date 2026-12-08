# Companion reply length and second-turn failure

19 November 2026.

## Observed causes

The reported first reply generated exactly 128 tokens, with `stop_reason: length`. Companion settings had inherited the studio's 128-token default and 256-token maximum. A length-stopped reply was displayed as complete without explaining the cutoff.

The next turn failed before generating output. Ollama's runner log records `CUDA error: shared object initialization failed` during warm-up and exit `0xc0000409`. The adapter sent `keep_alive: 0`, unloading the model after every reply. Each new message could therefore trigger another cold load. Switching from CUDA 13 to CUDA 12 had allowed one successful load, but did not eliminate the intermittent warm-up failure.

These observations establish a GPU runner loading failure; they do not establish its underlying driver or hardware cause. The upstream [Windows loading investigation](https://github.com/ollama/ollama/issues/17380) describes related intermittent symptoms. Ollama's [chat API](https://docs.ollama.com/api/chat) documents that zero keep-alive unloads immediately.

## Changes

- Companion replies default to **2,048 output tokens**, with selectable allowances up to **4,096**. This is a maximum, not a requested response length; normal end tokens still finish a short answer immediately. Limits remain to bound context use and runaway generation. Experiment requests retain their original 16–256 output-token range and separate UI setting.
- A one-time database version-2 migration upgrades old companion settings of 256 tokens or less to 2,048. It preserves conversation IDs, all turn snapshots, and other settings. Subsequent explicit choices are preserved. The live database was backed up before migration.
- Companion input budgeting reserves the selected output allowance plus 256 tokens for template overhead. The Ollama byte estimate and the actual generation request use the same bound. The maximum optional-memory share and recent-history priority still apply.
- A reply stopped by its allowance is labeled. **Continue reply** submits an explicit new turn asking to resume without repetition, using the retained previous answer. No automatic hidden continuation or duplicate generation is added.
- Ollama companion requests keep the model resident for **15 minutes** after a turn. This avoids repeated cold loading while chatting. Experiment requests retain their old unload behavior.
- If Ollama reports a recognized CUDA loading error before any response text, companion chat retries once with `num_gpu: 0` on the same installed checkpoint. Later companion turns in that server process retain CPU recovery. Recovery is reported in runtime status, saved per-turn metrics, and the UI. This may be slower than successful GPU execution.
- Partial streams, unrelated server errors, and experiment jobs are never automatically retried on another backend. Cancellation suppresses recovery. Actual Ollama error details are preserved instead of exposing only a generic HTTP 500.

## Verification

The automated suite passes **60 Python tests**, with three model-dependent skips. **19 JavaScript tests**, TypeScript, and the production build pass. Regression coverage includes single CPU recovery, next-turn residency, no retry after partial output, experiment isolation, context reservation, database migration, and explicit continuation.

A real two-turn check ran through the unified ASGI API, SQLite, scheduler, personality/context renderer, and the installed Ollama model, using a separate verification database. The first answer generated **312 tokens in 50.015 seconds** and stopped naturally. The second generated **24 tokens in 2.891 seconds**, also stopping naturally. Neither turn failed or needed CPU recovery in this run. Actual outputs and metrics are recorded locally in `.neuron-dj/chat-reliability-check.json`; this is a reliability check, not a persona-quality evaluation.

After restarting Figgy, reload the browser so an old tab does not resubmit its cached 128-token setting. A truncated old reply is preserved and can be continued. Failed turns remain visible and are excluded from future conversation history.

The restarted service was also checked over real HTTP on port 8791 using a separate conversation titled **Figgy connection check**. Two consecutive chat requests completed: “Ready.” in 13.531 seconds including cold loading, then “Working.” in 0.578 seconds with the model still resident. Records are in `.neuron-dj/live-api-recheck.json`. The existing user conversation reports its upgraded 2,048-token allowance and retains both prior turn snapshots. The live database is now version 2.
