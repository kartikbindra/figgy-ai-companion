# Figgy memory and voice

Implemented 19 November 2026.

## What was missing

Inspection found 15 completed chat turns and zero memory rows. Most of those turns had memory enabled. The previous learner only matched three literal forms: name, interest, and location. Interests also shared one key, so a new interest replaced the old one. Conversations were saved, but experiences and communication feedback were not becoming reusable memories.

The new schema-3 migration preserves conversations, backs the live database up before restart, and backfills previously completed turns according to the memory setting frozen on each turn. The inspected history produced six useful records: four conversation moments, one fact, and one communication preference. Generic commands and recall probes do not create meaningless personal memories.

## Learning and recall

- **Facts** require explicit user disclosures. Multiple interests have separate keys. Relationship mentions can be captured inside questions. Names, locations, and relationship statements retain their source turn.
- **Communication preferences** capture selected direct feedback about follow-up questions, humor, answer length, and unsolicited advice. Clearly temporary requests such as “no jokes tonight” stay in conversational context rather than becoming permanent defaults. Explicit per-conversation speaking settings and the current request still take priority.
- **Conversation moments** are short, dated user quotes and optional excerpts of Figgy's actual reply. They support references to past experiences and shared humor. These are source records, not independently verified biography or evidence of a personality trait.
- Extraction is a bounded local rule-based pass after successful chat completion. It adds no extra inference call. It is not a general-purpose LLM fact extractor and will miss some phrasings. The user can inspect and delete records in Memory.
- December 23: plain statements about diet, allergies, tastes, work, study, age, birthday, places, people, pets and favourites now become facts, along with "remember that…" and a few Hinglish forms ("mera naam…", "main … mein rehta hoon", "mujhe … pasand hai"). Stories, quotes and phrases such as "call me later" do not. A new city or a changed taste replaces the old one.
- Messages about suicide or self-harm are never saved, recalled or shown to the comedian again. Tool requests and questions about himself are not saved as events. The Dark Comedian's own replies are left out because the model repeats them.
- Search uses the current message first, matches related words such as pet and dog, and ignores common words. When nothing stored answers a question about him, the Dark Comedian is told to say so instead of inventing an answer.
- Messages sent before this change are not read again, so facts in them must be said once more.
- Failed, stopped, interrupted, and memory-disabled turns do not learn. Retries do not learn twice. A processed-turn ledger prevents deleted memories being recreated from the same historical turns at startup. A new explicit disclosure can create a new memory later.
- Retrieval searches all saved records with SQLite FTS5 stemming, with a keyword fallback when FTS5 is unavailable. A few topic aliases improve common relationship and solitude queries. There are no embeddings or claims of arbitrary semantic recall.
- Preferences are retrieved independently of topic. Personal-recall and invited-roast queries can retrieve sourced experiences even without matching a topic word. Broad personal recall uses compact user-only excerpts so several moments can fit. Topic-specific retrieval can include an old Figgy reply as quoted context.
- Recent conversation still has priority. Memories use at most 15% of the input budget. The chosen IDs remain visible under Settings used; completed turns show how many memories were recalled and saved. Successful use updates memory use counts. The prompt asks for relevant, occasional callbacks, rather than repeating the same anecdote or forcing humor.

The Memory workspace shows record kinds, source chat/date, learning coverage, and deletion controls. It displays the latest 200 records; retrieval searches the full index. `GET /api/v2/memories/status` reports counts and processed-turn coverage. Job snapshots include `memory_update: {enabled, learned_count, learned_ids}` when learning finishes.

## Voice controls

The Companion workspace now includes:

1. **Use microphone / Stop dictation:** speech becomes an editable draft. Stop recording, review the text, and press Send. Dictation never sends automatically and does not save audio in Figgy.
2. **Read aloud:** each generated reply can be spoken using an installed on-device system voice.
3. **Speak replies as they arrive:** opt-in phrase playback during generation. Existing history is not automatically replayed.
4. **Stop voice:** stops microphone capture and speech playback. Starting a new message, changing conversations, or leaving Companion releases voice activity.
5. **Voice settings:** recognition language/mode, system voice, and speaking speed. These preferences are saved in browser-local storage.

Browser dictation uses the Web Speech API, including prefixed implementations. Browser-service mode may send audio to the browser vendor's recognition service and may require connectivity. This is stated next to the microphone controls. It does not make the entire voice path offline. On-device mode requires browser support and an installed language pack; an explicit install button is provided where supported. There is no silent fallback from an explicitly selected on-device mode to online processing.

Read-aloud defaults to voices marked `localService` by the browser; online voices require an explicit opt-in. Replies are split into short utterances and can be spoken phrase by phrase during generation. Playback can be interrupted. Browser and OS voice availability vary. Unsupported recognition, denied microphone access, missing devices, network failures, and missing language packs receive visible messages; typing remains available.

The app uses [Web Speech recognition](https://developer.mozilla.org/en-US/docs/Web/API/Web_Speech_API/Using_the_Web_Speech_API) and [speech synthesis](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis). Search uses [SQLite FTS5](https://www.sqlite.org/fts5.html). No new voice model, paid API, Python voice dependency, or ESP32 service was installed.

## Verification and limits

71 Python tests pass, with three model-dependent skips. All 23 JavaScript tests pass, along with TypeScript and the production build. Coverage includes source-grounded extraction, multiple interests, cross-conversation recall, backfill, historical memory-off settings, deletion persistence, full-index search, visible learning metadata, microphone drafts, permission errors, workspace cleanup, short-utterance speech playback, explicit on-device mode, and opt-in automatic reading.

A real local-model recall check on a separate copy of the conversation database retrieved saved details and generated a grounded answer without a follow-up question. Its output and chosen memory IDs are saved in `.neuron-dj/memory-recall-check.json`, excluded from Git. The known CUDA loading failure triggered the existing same-model CPU recovery during that run.

Native browser inspection could not connect to its host, and the alternate browser runtime exited during initialization. Physical microphone capture and audible playback have not been verified here. Automated voice tests use test-only browser API doubles; they do not establish hardware or vendor-service availability. The user grants microphone permission in their browser when first using dictation.

Voice delivery follow-up: voice previews, optional browser online voices, a 1.5? default rate, faster presets, streaming speech, and actual model warmup are documented in [Voice and latency](VOICE_LATENCY.md). That guide contains current checks and measured timing limits.
