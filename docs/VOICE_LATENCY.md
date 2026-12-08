# Voice choices, faster delivery, and response latency

23 November 2026.

## Voice choices

**Heart (`af_heart`, US English)** speaks in the default Companion mode. Choose a personality to change both Figgy's conversational style and its Kokoro-82M voice. **Hear** plays a sample for the current voice. **Preview source → Local Kokoro-82M voice** lets you try your own text in that voice, even while the chat model is unloaded. **Ryan (UK English)** remains available under **Reply voice** as an online override for all modes.

| Personality | Local voice | Default pace |
| --- | --- | --- |
| Companion | Heart (`af_heart`, US) | 1.00× |
| Existentialist | Michael (`am_michael`, US) | 1.00× |
| Dark Comedian | Puck (`am_puck`, US) | 1.00× |
| First-Principles Thinker | Fenrir (`am_fenrir`, US) | 1.00× |
| Hopeless Romantic | Fable (`bm_fable`, UK) | 1.00× |
| Unhinged Villain | Michael (`am_michael`, US) | 1.00× |

Read aloud and automatic speech follow the mode recorded on each reply. Personality blends use the most heavily weighted mode, with Companion/Heart on ties.

Install local voice support using the project environment.

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[voice]'
```

The Python package includes the inference runtime. On first synthesis, Kokoro downloads the roughly 327 MB v1.0 model and the selected voice pack from Hugging Face. Figgy keeps one shared CPU model for both American and British pipelines; changing personality does not load another copy of the model. Later synthesis uses the local cache. [Kokoro usage](https://huggingface.co/hexgrad/Kokoro-82M) · [voice catalogue](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md)

Microsoft synthesis uses the community `edge-tts` client to reach the online speech service. It sends the preview or spoken reply text to Microsoft and requires an internet connection. Choose **Browser voices** to preview system speech. Figgy saves the preview source, preview voice, preview pitch, and speed in that browser. [edge-tts project](https://github.com/rany2/edge-tts)

The Windows voice inventory reports **Microsoft David Desktop (en-US)**, **Microsoft Hazel Desktop (en-GB)**, and **Microsoft Zira Desktop (en-US)**. The OneCore registry also lists English voices for India, the UK, and the US. Which voices appear in the web app depends on the browser; the app does not fabricate additional voice identities or infer gender from a name.

**Include browser online voices** is off by default. Enabling it reveals online voices supplied by the browser. Previewing one may send preview text to the browser provider. On-device voices are the default preview source.

## Speaking rate

Adjust the current voice's pace with the slider from **0.75× to 2.50×** in **0.05×** steps or try a preset. The **Hear** button repeats that mode's sample at your chosen speed. Figgy remembers a separate pace for each mode and applies it to Kokoro replies and previews. Browser and Microsoft voices use the existing speaking speed setting.

Browser preferences are stored at `figgy.voice.v4`. The first load from an older version selects Kokoro for replies and resets personality pacing to the auditioned 1.00× baseline. Existing browser and Microsoft speed settings, preview voices, dictation settings, and automatic-reading settings carry forward.

## Streaming speech and interruption

**Wait for full reply** is enabled by default when you turn on **Speak replies automatically**. Figgy starts speaking after text generation completes. Kokoro can synthesize up to 4,000 characters in one WAV for this mode and for **Read aloud**; its pipeline internally chunks longer phoneme sequences. Switch off the wait option to start playback during generation. That mode sends stable passages and keeps decimal fragments, common abbreviations, and hesitations with ellipses together.

Raw text offsets prevent repeated SSE snapshots or reconnects from repeating queued text. Figgy requests one clip ahead of playback. The next clip can start as soon as the current one finishes if synthesis is ready. Streaming playback can still catch up to text generation. **Stop voice** stops playback, discards pending clips, and suppresses automatic speech for the rest of the reply.

In six local requests to Ryan at 1.5×, MP3 requests took 1.3–2.3 seconds and the sampled comma, dash, and ellipsis pauses inside clips were 0.12–0.16 seconds. Requesting the remainder of a sentence only after its first clip finished added about 2.4 seconds between spoken words in the split sample, including leading and trailing clip silence. Sending the whole sentence as one clip preserved its comma pause and avoided the artificial cut.

The microphone can interrupt a generating/spoken reply: speech stops immediately and the active model job receives the existing cooperative stop request. Dictation remains a reviewable draft, with no automatic submission. Sending waits for the previous job's cleanup. Physical microphone and audio timing have not been verified by the automation host.

## Latency changes and measurement

- Ollama setup now performs a tiny real generation and primes the shared/default personality prefix before reporting **ready**. This moves cold loading and much of the initial prompt work into visible startup. It never learns facts or creates a conversation.
- Existing 15-minute model residency and same-model CPU recovery remain active. CUDA loading failures can still make startup slow; the app no longer marks a tags-only probe as a warmed model.
- SSE polling is reduced from 250 ms to 40 ms while preserving roughly ten-second heartbeats.
- The large audible wait for a whole answer is removed by phrase streaming. This changes delivery latency; it does not make every model token compute faster.
- Provider metrics now record first-text delay, model load time, prompt-token count, prompt evaluation time, and generation tokens/second. They are persisted with turns and shown inside **Settings used** as `response_metrics`.

Two warm direct-runtime baseline checks produced first text at 0.641 and 0.594 seconds, with complete replies at 6.625 and 4.953 seconds. A later real HTTP/SSE check of the restarted application measured:

| Check | First text at client | First speakable phrase available | Complete reply |
| --- | ---: | ---: | ---: |
| Initial question | 1.141 s | 2.875 s | 10.406 s |
| Follow-up | 0.625 s | 2.547 s | 5.766 s |

The first-phrase times are text-availability measurements, not measured speaker output. These short runs have different generated lengths and cache conditions, so they do not establish an improvement in raw model throughput. They establish successful warm streaming and show the waiting time that phrase playback can avoid compared with waiting for a full answer. Actual speech startup depends on the browser, OS, selected voice, and whether an online service is involved.

Local artifacts are `.neuron-dj/latency-baseline.json` and `.neuron-dj/latency-updated.json`. They use benign review prompts, not private conversation content. The model/checkpoint, input context capacity, memory rules, and response allowances were retained.

## Verification

88 Python tests and 23 subtests pass. All 31 JavaScript tests, TypeScript, and production build checks pass. New coverage verifies the exact Kokoro personality mapping, 24 kHz PCM assembly, API routing, browser migration, mode-aware playback, model warmup before readiness, timing metadata, voice selection, opt-in online voices, previews and faster rates, phrase playback during generation, duplicate suppression, explicit stopping, interruption, and split numbers/abbreviations.

Native browser automation remains unavailable in this session. UI tests exercise the production bundle with test-only browser speech APIs. Kokoro 0.9.4, Torch 2.15.0, the 327,212,226-byte v1.0 checkpoint, and all five distinct selected voice packs are installed locally. Every personality route passed both direct-provider and live `/api/v2/voice/local` synthesis checks with mono 24 kHz/16-bit output, healthy signal energy, and no detected clipping. Physical playback quality and microphone behavior must still be judged by listening in the user's browser.

API behavior follows the [browser voice inventory](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesis/getVoices), [speaking rate](https://developer.mozilla.org/en-US/docs/Web/API/SpeechSynthesisUtterance/rate), and [Ollama timing fields](https://docs.ollama.com/api/chat) references.
