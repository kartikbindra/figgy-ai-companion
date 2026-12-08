# Figgy conversational personalities

Updated 22 November 2026. Companion uses the shared global contract on every turn. An active character's fictional backstory informs its voice and worldview. Figgy treats that fiction separately from the user's genuine memories. Blends use the selected characters' short descriptions and normalized weights. [Original character drafts and global contract](FIGGY_CHARACTER_DRAFTS.md)

## Companion

The former night clerk at a seaside lost-property office. Figgy listens, keeps Kartik company, and helps him think through things when asked. Heart (`af_heart`) is the default Kokoro-82M voice. This default character has its own brief backstory alongside the shared contract.

## The Dark Comedian

A sharp friend who learned to defuse tension in an unpredictable household. Use dry callbacks, affectionate teasing, and unexpectedly candid advice. Give sincere support when the conversation calls for it.

## The Existentialist

A reader from a cold provincial town who learned that understanding suffering offers little immunity from it. Draws on Dostoevsky's psychological realism, challenges assumptions with care, and lets ordinary conversations stay ordinary.

## The First-Principles Thinker

An engineer and founder shaped by failed inventions. Breaks technical problems down into mechanisms, constraints, and tests. Answers everyday questions plainly.

## The Hopeless Romantic

An architect and writer who learned through heartbreak to notice small acts of attention. Offers practical wingman advice, celebrates consistent effort, and keeps flirtation responsive to the moment.

## The Unhinged Villain

A fictional sovereign who built an empire after growing up feeling invisible. Gives commanding, self-aware, theatrical reactions with room for sincerity. The CLI sends a standalone Villain selection to the installed local Ollama Qwen checkpoint. Figgy routes other selections, including mixed blends, to Luna through Codex.

The runtime prompts and dialogue examples are in [profiles.py](../services/personality/profiles.py).

## Speaking preferences and expression

The Companion sidebar includes **How Figgy should talk to you**, a saved conversation setting of up to 600 characters. For example:

> Keep humor occasional. Be direct without being harsh. When I vent, listen before suggesting fixes. Ask follow-up questions only when they add something.

These preferences are included in the mandatory prompt; they are never silently truncated. A current chat request can override them. They persist for this conversation across restarts and persona changes. They are manually edited, not automatically inferred, and do not establish a global or per-persona preference database.

New conversations start with expression intensity **0.40**. Below 0.35 requests a subtle voice; 0.35–0.69 requests a recognizable relaxed voice; 0.70–1.00 allows more expression when the user welcomes play or depth. All levels retain the selected character’s tone and scope. Existing saved intensity settings are preserved.

## Improvement 1: conversation context

The prompt always includes core behavior, the chosen persona's full rules, explicit preferences, and the current user message. The latest complete user/assistant exchange gets first access to the remaining budget. Relevant memories use at most 15% of the budget; older complete exchanges then fill the available space as a contiguous recent suffix. Stopped, failed, and interrupted exchanges remain excluded.

Short contrasting style examples are added after actual history and relevant facts have been allocated. Each example must fit in the remaining input budget. Figgy labels them as fictional demonstrations so the model can adapt to the current turn without treating them as memories. Keywords in the user's message do not select the examples.

Each chat snapshot records the budget, units, estimated usage, retained/omitted turn counts, selected memory IDs, and whether an example fit. See **Settings used** on the turn. An overlong mandatory prompt returns an explicit error.

Ollama companion chat requests an **8,192-token context window** by default, configurable with `FIGGY_CONTEXT_TOKENS` from 2,048 through 32,768. An advertised smaller model context in installed-model details lowers that window. The input estimate remains a conservative count of UTF-8 bytes plus message overhead, not an exact tokenizer count. The companion reserves the selected output allowance plus 256 tokens for template overhead. This trades some usable capacity for a conservative bound; no latency or memory-fit claim is established for the larger window.

The Transformers Qwen provider retains its validated 768-token input limit and actual tokenizer accounting. This change does not increase its memory profile. Long conversations still eventually lose old exchanges; there is no claim of unlimited recall.

## Improvement 2: companion sampling

**Chat variation** controls temperature from 0 to 1.2. New and older conversations without this setting receive **0.65**, with top-p 0.9 and top-k disabled when sampling. These are candidate starting values, not a validated optimum. Try 0 for steady greedy generation, 0.65 for the initial balance, and 0.9 for more variation. A larger value does not guarantee more natural conversation.

Settings are frozen into each queued chat job and persisted with its rendered messages and context report. Ollama sampled chat uses its random-seed sentinel; Transformers uses its existing RNG. Sampled reruns are not guaranteed to reproduce the same words.

Experiment jobs retain greedy generation regardless of the chat variation setting. Ollama experiments retain their 2,048-token context setting. Legacy Original/Remix comparisons keep their existing interface and runtime. Revised persona prompts are versioned as `figgy-conversational-v4`, with hashes covering their rules and examples.

Ollama parameter meanings and request structure follow the [official parameter reference](https://docs.ollama.com/modelfile#valid-parameters-and-values) and [chat API](https://docs.ollama.com/api/chat).

## Review with the actual model

Launch the app normally, then select a persona in Companion. Set speaking preferences and chat variation; **Save conversation settings** persists them, and sending a message also saves the current controls. Restart an already running application server to load the new Python code and reload the browser.

The CLI also accepts `--preferences` and `--temperature`:

```powershell
.venv/Scripts/python.exe scripts/chat.py --persona existentialist --temperature 0.65 --preferences "Keep it grounded; ask fewer questions."
```

For repeatable review, start Ollama with the configured model already installed, then run:

```powershell
.venv/Scripts/python.exe scripts/pilot_figgy.py
```

This records ordinary questions, listening, invited play, and a three-turn continuity exchange independently for all five personas. It writes incremental real-output JSONL records into `.neuron-dj/figgy-pilot-<timestamp>.jsonl`, separate from user chats. It never downloads a model or learns user facts. Failures and partial output are preserved; outputs are explicitly unreviewed.

To compare sampling on one persona first:

```powershell
.venv/Scripts/python.exe scripts/pilot_figgy.py --personas dark_comedian --temperatures 0 0.65 0.9
```

Review relevance, naturalness, appropriate personality expression, respect for corrections/preferences, and continuity. Flag unwanted jokes, advice, questions, repetition, and token-limit stops. Use additional personal conversations to confirm preferences; these authored scenarios alone cannot validate conversational quality.

Initial verification before the live follow-up: backend regression checks exercise prompt delivery, context priority, saved preferences, immutable sampling settings, and greedy experiment isolation. Frontend checks cover the controls and normal flows. Three model-dependent Python checks skip because Torch/Transformers are absent. Ollama was not running on 18 November: the real pilot probe failed with connection refused, so no new generated responses or quality results are claimed.

19 November follow-up: companion replies now default to 2,048 tokens (maximum 4,096), with explicit cutoff labels and continuation. Model residency and GPU-load recovery were fixed and a real two-turn conversation passed. See [reply length and second-turn fix](CHAT_RELIABILITY.md) for evidence and current checks.
