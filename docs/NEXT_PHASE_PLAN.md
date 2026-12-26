# Figgy next phase: replies under 3 seconds, small-model humor, two-model routing

**This is a handoff plan for the next agent.** Approved by the user on 2026-12-24. None of the work below has been done yet.

## Context

The proof of concept works, but it is too slow. The user wants:

1. **Voice starts within 3 s** of them finishing speaking, for chat and roasts. Heavy 8B work may take longer after a quick spoken acknowledgement. (User's choice, 2026-12-24.)
2. The 8B's comedian trainings (Reddit + CS2 replies, then best-reply preference pairs) repeated on **2B and 0.8B** abliterated Qwen, to see whether they improve.
3. Research-backed ways to make the humor better (weight editing, neuron steering).
4. An experiment: **small model for chat and roasts, 8B for heavy prompts and tool calls, a small router between them.**

The user rates humor **blind, in a browser page**, about 60 pairs per round.

## What the planning session found

**Why it is slow.** From 17 local-model replies in `%APPDATA%\Figgy Desktop\figgy.sqlite3`:

| Measure | Median | 90th percentile |
| --- | ---: | ---: |
| First token | 16.4 s | 73 s |
| Full reply text | 18.7 s | 76 s |
| Prompt evaluation | 15.6 s | 53 s |
| Prompt size | about 1,800 tokens | |
| Generation speed | 7.3 tokens/s | |

* `qwen.runtime()` (`services/comic/qwen.py:142`) hard-codes `cpu_only=True`, so everything runs on the i5-12500H. The RTX 3050 (4 GB, about 2.7 GB free at the time) is unused. The 8B (5.9 GB loaded) cannot fit in it. A 2B Q4 should.
* `qwen.answer()` (`qwen.py:229`) returns nothing until the whole reply is written and checked, with up to 3 attempts plus a fallback.
* `renderer/microphone.js` waits **0.96 s of silence** before it treats speech as finished.
* Whisper `small.en` (CPU, beam 3) and Kokoro (CPU, whole reply at once) run after that. **Neither has been timed.**

**Hardware and files.** 15.7 GB RAM, **15.3 GB free disk**, Ollama 0.40.15. Installed: the abliterated 8B, `figgy-8b-low-memory`, and the official (not abliterated) `qwen3.5:2b`. An abliterated 2B Q4 GGUF, its safetensors and llama.cpp b13171 are already in `.artifacts/comic/`.

**Past training** (`docs/DARK_COMEDIAN.md`). On the 8B, the Reddit/CS2 model lost to the untrained one, 32 to 5. Preference training did not win either (54 good of 108 untrained, at most 43 trained). Training made replies blander. The user has asked to try it on small models anyway, so do it behind cheap gates and keep the untrained model unless a trained one wins.

## Rules to follow

* Kaggle: use only the `kartikbindra` account and private notebooks. **Never re-push the data notebook** (it clears the Hugging Face secret). Use new notebook slugs per model size so the 8B outputs are not overwritten.
* Keep the data and trained models private (Reddit terms, CS2 set is CC BY-NC 4.0).
* The Dark Comedian is the only personality. Crisis messages keep the fixed helpline reply on every route. Sums stay in code (`services/comic/sums.py`).
* Ask before each model or file download, with its size.
* Leave the two untracked `ASDP_*` files alone. Commit only when the user asks.
* Chat history is private. Do not send it to Kaggle or any online service without asking.

## Phase 0: measure (do first)

1. Time each stage of a spoken turn: silence wait, `/api/microphone`, model first token and total, number of retries, `/api/speech`. Store them in the turn's `metrics`, which already holds the model timings.
2. Add `scripts/bench_latency.py`: 20 fixed messages and recorded WAV clips through STT, `qwen.answer()` and Kokoro. Report median and 90th percentile.
3. Record the baseline in `docs/LATENCY.md`.

## Phase 1: get under 3 seconds

Target budget (goals, not measurements): silence 0.5 s, speech-to-text 0.8 s, model 1.0 s, first audio 0.6 s.

| Change | Where |
| --- | --- |
| Make device choice per model, not hard-coded CPU. Run the 2B fully on the GPU and keep it loaded. The existing GPU-failure recovery stays | `qwen.runtime()`, `services/providers/ollama.py` |
| Try the abliterated 2B (`huihui_ai/qwen3.5-abliterated:2B`, 1.9 GB, or import the local GGUF) | `FIGGY_COMIC_MODEL` |
| Cap chat replies near 80 tokens instead of 512 | `qwen.MAX_TOKENS` |
| Send no tool list on the chat route, which shortens the prompt | `qwen.build()` |
| Keep the reply checks but stop retrying once the time budget is spent | `qwen.answer()` |
| Speak the first sentence while the second is synthesised | `speak()` in `renderer/app.js` |
| Cut the silence wait to about 0.5 to 0.6 s and check it does not clip the user mid-sentence | `speechEnd` in `renderer/microphone.js` |
| Time Whisper with beam 1, then `base.en`. Change only if accuracy holds on the clips | `services/providers/whisper_speech.py` |

**Gate:** 90th percentile end-of-speech to first audio under 3 s over 30 chat turns, on mains power. If it fails, report which stage is over before changing anything else.

## Phase 2: untrained 0.8B and 2B against the 8B

1. Same prompt and decoding for all three. Turn thinking off.
2. Run `scripts.pilot_comic_tools` (plain and `--holdout`) and `scripts.pilot_comic_talk --script 1` and `2`.
3. Build the blind rating page, following `services/comic/review.py` and `review.html`. Two hidden replies, pick left, right or neither, saved at once. Use 60 **new** everyday lines, since old test lines have been seen.
4. Note loops, garbled text, invented facts and speed.

**Gate:** drop the 0.8B if it is often incoherent. Carry on with the 2B unless it fails the same way.

## Phase 3: repeat the 8B trainings on the small models

**Models:** `huihui-ai/Huihui-Qwen3.5-2B-abliterated` (revision `b2e291a65f29a9b148981fa5299caea5d35bd4c8`, pinned in the repo, Apache 2.0) and the matching 0.8B (confirm the repo name and pin a revision).

**Code changes needed.** The pipeline is written for the Qwen3 8B:

* `services/comic/kaggle.py`: make `BASE`, `REVISION` and notebook slugs arguments.
* `tune.py` `render()` and `tool_example()`: Qwen3.5 uses a different chat and tool-call layout. Use the tokenizer's chat template and compare the result with the prompt Ollama actually builds.
* `tune.py` `Tuner`: check the loader class, the `transformers` version and the LoRA module names on the real Qwen3.5 model. The probe layers `(14, 18, 22, 26, 30, 36)` assume 8B depth.
* **Choose the training rows once, with the 8B.** `tune.py` scores replies with the model being trained, and a 2B is a weak judge. Run a picks job on the 8B that saves every chosen row (today it saves only samples), then train both small models on that same file.
* Preference training (`prefer.py`): rejected replies must be **each small model's own** drafts (`drafts.py`). Reuse the better replies in `.artifacts/comic/data/pairs.json` and add the user's Phase 2 picks.

**Order:** short `trial` run, then stage one plus stage two, then a strength sweep at 0, 30, 50 and 70% (`compare.py`), then preference training from the untrained model and from the best adapter.

**Ship path:** merge the adapter, convert to Q4_K_M GGUF, import into Ollama. A Qwen3.5 import probably needs `RENDERER` and `PARSER` lines in the Modelfile. Verify with a tool call after import.

**Gate:** a trained model is installed only if it wins at least 37 of 60 decided blind pairs against the **untrained model of the same size**, keeps tool and echo scores, and invents no more facts. Update `docs/DARK_COMEDIAN.md` with the result either way.

## Phase 4: humor without more training

Run on whichever small model won, cheapest first. Each is compared blind, the same way.

**A. Pick the best of several.** With the 2B on the GPU, write 3 replies and choose one. Train a small ranker on the user's ratings. The old probe scored 0.56 on generated replies (0.5 is a coin toss), so require it to do clearly better on held-out ratings. Count the time against the 3 s budget.

**B. Activation steering.** Take the difference in average activations between replies the user rated funny and ones rated flat (or a witty-deadpan prompt against a polite-assistant prompt), per layer. Export it as a llama.cpp control vector and sweep layers and strength with `--control-vector-scaled` and `--control-vector-layer-range`. A scale of 0 must reproduce the baseline and an extreme scale must visibly change it. Ollama is not known to load control vectors, so this likely runs through `llama-server`. `services/comic/runtime.py` already wraps it.

**C. Neuron steering** (the "Evil Qwen" method). This is steering at run time, not a weight edit: two MLP neurons in Qwen3.5-**4B** were pushed. Neuron numbers do not transfer to the 2B or 0.8B. Find your own by contrasting mocking and polite text, then export as a control vector. See [neuron-steering](https://github.com/metrovoc/neuron-steering).

**D. Weight-space edit** (the 0.8B math result). It changed 0.016% of weights to remove one direction that caused reasoning loops. It switched off a bad habit and added no new skill, so aim it at measurable habits: the "You're the first person who…" opener, echoing, sympathy. For layers that write the unwanted direction `u`, take the top columns `S` of `down_proj` and set `W[:,S] ← W[:,S] − α·u(uᵀW[:,S])`. Compare against a random direction of the same size on the same columns. Judge on held-out lines.

Sources: [Weight-Space Programming](https://www.alphaxiv.org/abs/2611.weight-space-programming), [procedure as an agent skill](https://github.com/di37/weight-space-programming-skill/blob/main/SKILL.md), [replication](https://arxiv.org/pdf/2611.20953), [released 0.8B edit](https://huggingface.co/RikiyaT/Qwen3.5-0.8B-weight-space-programming). The planning session did not read the original method in full (the replication PDF would not extract). Read both before implementing. These results are recent and not about humor.

## Phase 5: two models and a router

```
speech → text → crisis check → desktop command parser → sums
      → router ─ chat/roast ─→ small model (GPU, no tools)
               └ tool/heavy ─→ spoken "hang on" clip → 8B (CPU, tools)
```

**Router, in order of work:**

1. **Rules first, as the baseline:** `qwen.intent()`, `asks_about_himself()` and the desktop parser (`renderer/commands.js`) already separate much of this.
2. **Small classifier:** sentence embeddings from `all-MiniLM-L6-v2` (already cached on the laptop) plus logistic regression with three classes: chat, tool, heavy. It runs on the CPU in milliseconds. Keep it only if it beats the rules.
3. **Training data:** `tests/vague-requests.json`, `vague-holdout.json`, `OPENERS`, `lines.txt`, plus about 500 new labelled lines and hard cases ("alarms are a scam" is chat). Keep a test set that is never trained on.
4. **When unsure:** tool-like wording goes to the 8B, everything else to the small model.

**Not recommended:** Jev is a hosted service, so every message would leave the laptop. CLM is built on a frozen 8B encoder and needs a GPU that is not free here. Both claims come from blogs and were not verified ([CLM write-up](https://goremy.ai/blog/articles/clm-vs-jev-system-1-decision-models-compared), [alternatives](https://pinggy.io/blog/best_open_source_jev_alternatives_self_hosted_decision_models/)).

**Code:** new `services/comic/router.py`. `qwen.py` gets two runtimes and `build()`/`answer()` take the route. `figgy_desktop.py` warms both and records the route in provenance. `figgy_cli.py` uses the same function. Env: `FIGGY_COMIC_MODEL` (chat), `FIGGY_TASK_MODEL` (8B), `FIGGY_ROUTER=off` to fall back to one model. Both models must be allowed to stay loaded (16 GB RAM is tight, so check for swapping).

**Expect the 8B route to stay slow** (roughly 20 s on CPU today). Two things to measure:

* Let the 2B handle tool calls. If it scores within 2 requests of the 8B on both tool sets, propose that to the user, leaving the 8B for heavy prompts only. This differs from their proposed split, so it is their call.
* Trim the 8B's prompt, which is where most of its time goes.

**Gate:** at least 95% routing accuracy on the held-out set, no tool score below the single-8B setup, and the Phase 1 latency gate still met with both models loaded.

## Verification

* `.\.venv\Scripts\python.exe -m pytest` and `npm test` in `apps/figgy-desktop` (check `package.json` for the script).
* `scripts.pilot_comic_tools` with `--holdout`, and `scripts.pilot_comic_talk --script 1`. Write new holdout requests, since the old ones have been seen.
* `scripts/bench_latency.py` before and after every phase.
* A real spoken session in the desktop app, and one through the handheld over USB (close the app before any upload).
* Tests to add: router labels, GPU/CPU choice per model, first-sentence speech, crisis reply on both routes.

## First actions for the next agent

1. Phase 0 timing and baseline.
2. Phase 1: 2B on the GPU. This is the biggest expected win and needs no training.
3. Phase 2 rating page and first blind round with the user.
4. Then Phases 3 and 5 in parallel (training waits on Kaggle), and Phase 4 last.
