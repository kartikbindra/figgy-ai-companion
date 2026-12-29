# Spoken reply latency

## Baseline: commit 77cf611, 8B on the CPU

Measured on 25 December 2026, on an untouched copy of the code before any speed work.

**Machine:** i5-12500H, 15.7 GB RAM (about 1.6 GB free before the run), RTX 3050 laptop GPU with 4 GB, Windows 11, mains power, Balanced power plan. Python 3.12.7, Ollama 0.40.15. Model `huihui_ai/qwen3-abliterated` (8B), 0% in video memory. Whisper `small.en` and Kokoro on the CPU.

**Method:** `scripts/bench_latency.py`, 20 fixed everyday messages, one at a time: transcribe the clip, answer the message with `qwen.answer()`, speak the reply with Kokoro. The messages form one conversation with no saved memories. One run.

```powershell
git worktree add --detach <folder> 77cf611
.\.venv\Scripts\python.exe scripts\bench_latency.py --repo <folder> --model huihui_ai/qwen3-abliterated --messages 20
```

| Stage, seconds | Median | 90th percentile | Samples |
| --- | ---: | ---: | ---: |
| Silence wait (the setting, not measured) | 0.96 | 0.96 | 20 |
| Speech to text | 2.90 | 3.56 | 20 |
| Model, first token | 4.56 | 7.55 | 20 |
| Model, full reply | 8.13 | 15.93 | 20 |
| Model attempts (a count) | 1.0 | 2.1 | 20 |
| Speech, whole reply | 3.96 | 5.19 | 20 |
| Speech, first sentence only | 1.47 | 2.02 | 20 |
| **Estimated total to first audio** (whole reply, as this code speaks it) | **16.19** | **23.94** | 20 |
| Estimated total if only the first sentence were needed | 13.52 | 20.22 | 20 |

Not in the percentiles:

| | Load | First call |
| --- | ---: | ---: |
| Model | 58.6 s | 4.7 s |
| Kokoro (the load includes importing PyTorch) | 39.3 s | 1.4 s |
| Whisper | 5.8 s | 1.8 s |

No message failed and none was taken as a tool request. Whisper returned 16 of the 20 clips word for word.

**The model is the largest stage**: a median of 8.1 s of 16.2 s, and most of the spread, because a rejected draft is written again (three of the 20 messages needed a second or third attempt). Speaking the whole reply comes next, then speech to text. No single change reaches 3 s: speech to text and the silence wait alone take 3.9 s at the median.

## After Phase 1: models and speech recognition on the GPU

Measured on 25 December 2026, on the same machine, mains power, with the uncommitted Phase 1 changes. **The gate (90th percentile under 3 s) is not met.**

What changed: Ollama places the chat model on the GPU, Whisper `small.en` runs on the GPU when at least 1 GB of video memory is left, replies are capped at 80 tokens, retries stop after 1.5 s once there is a reply, the silence wait is 0.55 s, Kokoro uses 6 threads, the app speaks the first sentence (or the first clause of a long one) while the rest is synthesised, and both speech models are warmed at launch.

20 messages each, one run each:

| Stage, seconds | 2B median | 2B p90 | 8B median | 8B p90 |
| --- | ---: | ---: | ---: | ---: |
| Silence wait (setting) | 0.55 | 0.55 | 0.55 | 0.55 |
| Speech to text | 0.53 | 0.58 | 0.58 | 0.63 |
| Model, first token | 0.30 | 0.33 | 0.46 | 0.57 |
| Model, full reply | 0.55 | 0.76 | 3.12 | 3.99 |
| Speech, first sentence | 1.82 | 2.68 | 1.46 | 2.27 |
| Speech, whole reply | 2.83 | 4.59 | 3.71 | 4.76 |
| **Estimated total to first audio** | **3.40** | **4.32** | **6.14** | **6.83** |
| Baseline total (8B on the CPU) | | | 16.19 | 23.94 |

* 2B: `figgy-2b`, the abliterated Qwen3.5 2B Q4_K_M, all 1.4 GB in video memory. Whisper is beside it (about 1.9 GB used in all).
* 8B: `huihui_ai/qwen3-abliterated`, 39% in video memory, with Whisper beside it.
* The totals assume the first piece of speech, which is what the app now waits for.
* No reply needed a second attempt. Whisper returned 16 of 20 clips word for word, as in the baseline.

**Speech synthesis is what remains.** Kokoro on the CPU takes about 40 ms a character after a fixed cost, and never much under 0.9 s. Even with a very short first piece, the 2B's sum would be about 2.5 s at the median and close to 3 s at the 90th percentile, and real replies often open with 40 to 60 characters. Passing the gate needs faster synthesis (a GPU build of PyTorch or another runtime, both of which mean a download) or a shorter silence wait and openings.

Other measurements:

* **8B placement**, three or four warm replies each: CPU 7.6 tokens/s with first token 2.4 to 5.0 s; Ollama's own split (39%) 9 to 11 tokens/s and 0.45 to 0.5 s; 20 layers (54%) 13 to 15 tokens/s; 24 layers (63%) 15 to 16 tokens/s with 0.3 GB free. Ollama's split is kept, because 20 layers leave no room for Whisper.
* **Whisper**, 21 clips: GPU 0.3 s against 1.6 s on the CPU alone and about 2.7 to 3 s with a chat model running. Beam 1 saved under 0.1 s and changed punctuation only, so beam 3 stays. `base.en` is not on the laptop.
* **Tool requests** (`scripts.pilot_comic_tools`, one run): the 8B got 47 of 49 right with the 80-token cap. The 2B got 10 and 12 of 49 in two runs, and 11 of 49 with the original code on the GPU. All runs left ordinary chat alone (44 of 44).
* **Leaving the tool list out for chat** made the 2B's replies about three times longer and slower (median 1.04 s against 0.39 s over 8 turns), so it is still sent every time.

## The roast voice on the 8B, evening of 25 December

12 messages, one run, laptop warm (81 to 85 °C) from other tests.

| Stage, seconds | Median | p90 |
| --- | ---: | ---: |
| Silence wait (setting) | 0.55 | 0.55 |
| Speech to text | 0.56 | 0.65 |
| Model, sad check and full reply | 3.53 | 4.02 |
| Speech, first sentence | 2.12 | 2.61 |
| **Estimated total to first audio** | **6.74** | **7.49** |

Things tried, none of them switched on yet:

* **More of the 8B on the GPU.** With `OLLAMA_FLASH_ATTENTION=1` and `OLLAMA_KV_CACHE_TYPE=q8_0`: Ollama's own split 3.47 s against 3.61 s before; 18 layers with a 4,096-token context 2.94 s and 1.2 GB still free; 20 layers with the usual 6,144 tokens 2.72 s but only 0.87 GB free, less than Whisper needs. 12 messages each.
* **Speaking the first sentence while the rest is written.** On 8 messages it brought the first sound forward by 0.5 to 1.2 s on 4 and did nothing for the other 4, which were one long sentence. The median did not move. Kokoro was about 0.2 s slower while the model was writing.
* **Kokoro on the CPU.** About 95% of its time is in the audio decoder. 8 threads took 1.66 s against 1.88 s with 6, on 4 short lines without the model running. bfloat16 failed with the installed PyTorch. int8 layers were not tested properly, because the failed bfloat16 setting was still on.

## 28 December 2026: no cuts inside a sentence

The app used to cut an opening sentence of more than 60 characters at its first comma, semicolon, colon or dash, and speak the two halves separately. Kokoro adds silence to both ends of each piece, so the join was a stop of 0.78 to 0.91 s on 4 test lines. Spoken whole, the longest silence in the same lines was 0.08 to 0.20 s, whichever mark was used. The cut is gone. The totals above were measured with it, so a reply that opens with a long sentence now starts later than they say. The new totals have not been measured.

## Limits

* The total is a sum of separately timed stages. It leaves out encoding the recording, the local HTTP requests, the app's 160 ms polling and audio decoding.
* **The clips are synthetic.** Kokoro speaks them, so they are cleaner than a real microphone: no room noise, hesitation or distance. They time Whisper but do not prove transcription accuracy.
* **Real use has been slower.** 17 earlier replies in the app had a median first token of 16.4 s (90th percentile 73 s) and about 1,800 prompt tokens. The benchmark has no saved memories and little else running. The gap has not been explained, so compare benchmark runs with each other, not with a spoken session.
* 20 samples make the 90th percentile rough. One slow reply moves it.
* The first-sentence figures in the table split at the first full stop. The script now follows `renderer/sentences.js` more closely, which also keeps a very short opening with the next sentence.

## Running it

Start Ollama, then:

```powershell
.\.venv\Scripts\python.exe scripts\bench_latency.py --messages 20
```

`--model` picks an Ollama model, `--stages stt,model,tts` picks stages (a total needs all three), `--json` prints JSON, `--log <file>` saves each result as it lands. The default is 5 messages, too few for a percentile worth quoting. With the 2B, a 3-message run took about 1.5 minutes, much of it loading; the 8B on the CPU takes longer. Clips are cached in `.artifacts/latency/`, which Git ignores. The script runs Hugging Face offline, so a missing model is an error and nothing is downloaded.

## Timings saved by the app

Each turn's `metrics` in the desktop database holds:

| Key | Meaning |
| --- | --- |
| `silence_seconds` | Quiet needed to end an utterance (the detector's setting) |
| `microphone_seconds` | Encoding the recording plus `/api/microphone` |
| `first_token_seconds`, `seconds` | The accepted model attempt |
| `answer_seconds`, `attempts` | All model attempts |
| `reply_seconds` | Sending the message until the reply was complete, as the window saw it |
| `speech_seconds` | Reply complete until the first audio |
| `first_audio_seconds` | End of speech until the first audio |

Typed messages have no microphone or end-of-speech values. The handheld plays audio itself, so its turns have no `silence_seconds` or `first_audio_seconds`; `speech_seconds` there is the time to hand over the whole reply's audio, and the USB upload of the recording is not counted.

## 29 December: the first sentence is spoken while the rest is written

Measured from the end of the recording to the first sound, with the real server, model, Whisper, Kokoro and window code. A script stood in for the board: it sent the clips, asked for the reply in the same 2 KB pieces, and started playing at the same buffer level as the sketch. The switch-off wait of 0.3 s is not included. The mean voice, 39% on the GPU, 1.1 GB of memory free. Old and new took turns, five messages at a time, on one server.

| Seconds | Median | Slowest | Messages |
| --- | ---: | ---: | ---: |
| Whole reply first (old) | 8.9 | 12.1 | 10 |
| First sentence first (new) | 4.7 | 6.5 | 10 |

The two sets used different messages, so small differences mean nothing here. Old means the whole reply in one clip, untrimmed silence and a 12 KB buffer. In the new set, 2 of 10 replies paused for more than 0.4 s between sentences (0.44 s and 1.13 s). Not measured on the real board.

## 30 December: why the voice is slow, and what helps

The full-speed setting, the merged weights and speaking in pieces were built the same day, the pieces for the desktop only. The steps are in [LATENCY_PLAN.md](LATENCY_PLAN.md), step 7.

About 90% of Kokoro's time goes to its last stage, which turns the planned sentence into sound. Nothing plays until the whole sentence is finished.

**Windows sometimes runs the voice at reduced speed.** Windows can move a program without a window of its own to a power-saving mode, and Figgy's Python service is one. A program can ask not to be slowed (`SetProcessInformation`, execution speed throttling off). The same 51-character sentence in the real app, five tries each, taking turns:

| Median seconds | Windows decides | Full speed asked |
| --- | ---: | ---: |
| Figgy window open | 2.40 | 1.02 |
| Pet mode | 1.08 | 1.00 |
| After building it: window in front, six tries | 0.94 | 0.93 |
| After building it: window minimised, six tries | 1.85 | 1.16 |

Windows decides when to do this, so the gain varies. In a separate program it was 1.98 against 1.13 s one time, and 0.95 against 0.93 s another. Forced into power saving it took 5.94 s. So the setting matters most while Figgy is behind other windows or minimised.

**Merged weights.** Kokoro's 89 split layers are now worked out once, when it loads. With the same random seed the sound is identical, sample for sample. The gain is small: 0.64 to 0.60 s for 17 characters and 1.87 to 1.82 s for 96.

**Speaking in small pieces.** Plan the whole sentence, then make and play the sound in pieces, with the voice's average loudness figures in place of the sentence's own. With full speed asked and the model's weights merged, median of three:

| Sentence | Whole sentence | First piece |
| --- | ---: | ---: |
| 17 characters | 0.73 s | 0.34 s |
| 51 characters | 1.05 s | 0.41 s |
| 96 characters | 2.11 s | 0.51 s |

No gaps between pieces with the model idle. While the 8B was writing, two tries: the first piece of the 51-character sentence took about 1.0 s against 2.3 to 3.1 s for the whole sentence, but the longest gap was 0.27 to 0.56 s. The 96-character try failed on a timeout and is not counted. The sound differs from today's by 2.7 to 4.7 dB, against 1.3 to 1.8 dB between two ordinary runs, so it needs a listening test. Samples are in `.artifacts/voices/pieces-test`.

**Built: pieces without pauses.** Each piece arrives with the number of seconds it is safe to wait, worked out from how long that piece took, plus 25%. With no extra, 5 of 10 test sentences had a pause while the 8B was writing; with 25%, none had one over 0.05 s, for about 0.1 s more waiting. Real replies in the real app, with the mean voice and volume at 0, after the app had finished loading:

| Median seconds | Whole sentences, 5 replies | In pieces, the same 5 questions | In pieces, all 10 replies |
| --- | ---: | ---: | ---: |
| First sentence written, to first sound | 2.31 | 0.75 | 0.98 |
| Message sent, to first sound | 4.87 | 4.28 | 4.66 |

None of the 10 replies had a pause; five were in pet mode. The second row also depends on how long the 8B takes to write its first sentence, which varied more than the voice did, so compare the first row. The slowest voice wait was 1.89 s.

**Short sentences are still made whole.** The average levels do not fit them: "Oh." came out silent, and "Sure thing." 4 to 8 dB too quiet. At 2.2 s of sound and above, pieces stayed within 2.5 dB of the usual loudness in every half second.

For roughly the first 15 s after opening, the voice is still loading behind the 8B; a first reply then waited 6.25 s for it. The handheld still gets whole sentences.
