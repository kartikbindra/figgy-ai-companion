# Plan: from the end of speech to Figgy's first word

Written 29 December 2026. Steps 1 to 3 were built the same day, and so was the clip trimming from step 4. The new firmware compiles but is not on the board yet. Measurements are in [LATENCY.md](LATENCY.md).

**Goal:** a median of 3 s on the handheld with the 8B and the mean voice, from switching off to the first word. Steps 1 to 5 should reach about 3.3 s, so one option from step 6 will probably be needed.

## Where the time goes now

Seven spoken handheld replies on the night of 28 to 29 December took a median of **12.3 s** (7.5 to 17.9 s) from the PC having the recording to the reply's audio being ready. An eighth took 105 s, because it waited for the failed load and then a second load on the CPU. All eight ran on the CPU. The switch, the hand-overs and the start of playback come on top.

The CPU was not a choice. At launch the 8B failed to load on the graphics card (`CUDA error: shared object initialization failed`), and `cpu_recovery` in [ollama.py](../services/providers/ollama.py) then stays on until Figgy is restarted. The laptop had 1.7 GB of memory free at that moment. The same load, 13 of 37 layers, worked an hour later with 7.2 GB free. That is one try each, so low memory is the likely cause and not a proven one.

| Stage on the handheld, seconds | Tonight, CPU | With the GPU working | After steps 1 to 5 |
| --- | ---: | ---: | ---: |
| Switch-off wait (`SWITCH_OFF_MS`) | 0.30 | 0.30 | 0.15 |
| App notices the recording (asks every 0.4 s) | 0.20 | 0.20 | 0.02 |
| Speech to text | 0.67 | 0.65 | 0.25 |
| Model, until there is something to speak | 10.0 | 2.8 | 1.5 |
| Kokoro | 2.3 | 2.3 | 1.2 |
| Playback starts, then silence inside the clip | 0.35 | 0.35 | 0.15 |
| **Total, about** | **13 to 14** | **6.6** | **3.3** |

The first column is measured, except the switch, notice and playback rows, which come from the code. The second uses tonight's bench runs. The third is an estimate, and each step below has to confirm its part.

Measured tonight for this plan, mean voice, 8B with 39% on the GPU:

* 14 ordinary messages: the whole reply took a median of 2.71 s and the first sentence was ready at 1.48 s. Four of the 14 were a single sentence, so they gain nothing in this stage.
* In 69 saved mean-voice replies, 57 had two or more sentences, and the first piece was about half the text.
* Kokoro, without the model running: 0.7 to 0.8 s for 20 characters, 1.2 s for 53, 1.9 s for 84. Going from 6 to 8 threads saved 0.03 s, so that is not worth doing.
* Every clip starts with 0.24 to 0.28 s of silence before the first word.

## Steps, in order

### 1. Keep the 8B on the GPU (saves about 7 s)

* After a failed GPU load, answer on the CPU, then try the GPU again while Figgy is idle and memory is free, instead of staying on the CPU until a restart.
* Check free memory before the first load. If it is low, say so in the window and name the fix: close something.
* Show "running slowly on the CPU" in the window, so this cannot go unnoticed again.
* Record the GPU share with each turn's metrics.

**Check:** force a failed load, then see the next idle retry succeed. Ten launches with normal apps open all end on the GPU.

**Result:** built. A model placed on the CPU on purpose moved back with 39% on the GPU in 14 s. A real failed load has not happened since, and the ten launches have not been done. The window says when replies are slow and why. A failed move is tried again after 1, 2, 4 minutes and so on, up to 30.

### 2. Measure the handheld properly (saves nothing, but the rest depends on it)

The handheld's turns have no first-sound time. Have the board report when the switch went off and when the speaker started, on its own clock, and save the difference with the turn.

**Check:** the figure agrees with a phone recording of five turns to within 0.1 s.

**Result:** built, and it works with a stand-in for the board. It needs the firmware upload and the phone recording.

### 3. Speak the first sentence while the rest is written (saves about 2.4 s)

* `qwen.answer()` holds the reply until it has checked all of it. Check the first sentence alone (reciting, repeating his words, worn phrases), then release it. Later sentences can only be trimmed, not rewritten.
* Release nothing while a tool call is still possible, or for sums and the crisis reply, which stay as they are.
* Kokoro starts on that sentence at once. The desktop already plays sentence by sentence.
* The handheld gets the whole reply as one clip today, and a short packet means the end. It needs an "is there more?" answer, which means a firmware upload.

**Risks:** a weak second sentence can no longer trigger a rewrite. Kokoro was 0.2 s slower with the model running. If the second sentence is late there will be a gap, so measure gaps too.

**Check:** 30 messages. First sound improves by 2 s at the median, no gap over 0.4 s, and tool requests score the same as before.

**Result:** built. With the stand-in board, first sound went from a median of 8.9 s to 4.7 s, 10 messages each. All 20 tool lines went right. The gap check failed: 2 of 10 replies had a gap over 0.4 s (0.44 s and 1.13 s), because Kokoro is slower while the model is still writing.

### 4. Remove the small waits (saves about 0.7 s)

* Trim the silence at the start of each clip to 0.03 s. **Done with step 3**, together with the 0.7 s at the end, which would have become a stop between sentences.
* Tell the app about a recording or a finished sentence at once, instead of it asking every 0.4 s and 0.16 s.
* Try a switch-off wait of 0.15 s in place of 0.3 s. It is there to ignore contact bounce, so test it on the real switch.

### 5. Transcribe before the speech has ended (saves about 0.4 s)

* The handheld already streams the clip while you talk. Transcribe what has arrived, and at the end only do the last part.
* On the desktop microphone, start transcribing after 0.25 s of quiet and drop the result if speech resumes. The 0.55 s wait then hides most of the transcription.

**Check:** the same words as today on the 20 bench clips and on 10 real recordings.

### 6. Only if the goal is still missed

| Option | Expected | Catch |
| --- | --- | --- |
| More layers on the GPU (18 layers, 4,096-token context, compressed cache) | Model 20 to 25% faster, measured on 25 December | Leaves 1.2 GB, just enough for Whisper. Shorter chat memory |
| Kokoro on the Intel graphics through OpenVINO | Unknown. No published figure for this chip was found | Needs a download and a listening test, because the voices must sound the same |
| A smaller model | Model under 1 s | Already judged less funny, so this is the last resort |

### 7. Make the voice start sooner (added 30 December, first four built, on the desktop)

Measurements are in [LATENCY.md](LATENCY.md), under 30 December. In this order:

1. **Ask Windows not to slow the voice.** A few lines in the Python service. In the app this took a sentence from 2.40 to 1.02 s with the window open. Uses more power while he speaks, and the sound does not change. **Done:** 1.85 to 1.16 s with the window minimised, no difference with it in front.
2. **Merge the model's weights when it loads.** **Done:** identical sound, about 0.04 s faster per sentence.
3. **Speak in small pieces.** First sound after 0.3 to 0.5 s in place of 0.7 to 2.1 s. **Done on the desktop**, after the user compared samples: 2.31 to 0.75 s from the first sentence to the first sound. Sentences under about 2.2 s are still made whole, because pieces made them too quiet. The handheld still gets whole sentences.
4. **Hold back a little sound before starting** while the 8B is still writing, because that is when gaps appear. **Done:** each piece says how long to wait. No pauses in 10 real replies. The 30 messages have not been run.
5. Only then try the Intel graphics (step 6).

Not planned: filler sounds such as "hmm" before the reply. They would improve the number without making the answer arrive sooner.

## Rules for each step

One step at a time, with `scripts/bench_latency.py` before and after on mains power, and the result added to LATENCY.md. A step that does not deliver at least half of its estimate gets undone. Nothing is downloaded without asking.
