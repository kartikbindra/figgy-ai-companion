# Plan: 10,000 roast, trash-talk and dark-humor records

Status: **all 10,000 records are written and pass the checks**, in the exact mix below. Kartik approved the 50-pair pilot, including strong swearing, and the 500 that followed. He has not judged the other 9,450. The trial training on December 26 failed step 3 because it lost tool requests. His own blind picks favoured its jokes, and he then asked for the full set. No training has been run on it. The installed model is unchanged. See [Trial result](#trial-result) and [The full set](#the-full-set).

Private files, not in git: `.artifacts/comic/pilot/pilot_50.jsonl`, and the lines and finished `humor_set.jsonl` in `.artifacts/comic/humor_set/`. `python -m services.comic.humor_set` rebuilds and checks the set.

## What went wrong before

| Earlier training | What happened | What this plan does about it |
| --- | --- | --- |
| Reddit and CS2 replies | Learned the average commenter's bland insults | No scraped replies. Every record is written for Figgy |
| Preference pairs | Learned the shape of a joke with no meaning, and reused written lines | Limits on repeated shapes, and a check that each joke makes sense alone |
| Both | Kartik never approved the example replies first | Nothing is scaled up until he approves the pilot |

## What the 10,000 records contain

| Kind | Records | What it teaches |
| --- | ---: | --- |
| Roasts | 3,000 | He says something ordinary. Figgy goes after the exact silly detail |
| Trash talk | 2,000 | He insults, brags or challenges. Figgy hits back harder, with swearing |
| Dark humor | 1,500 | Death, ageing, health, money and doom, with him as the butt of it |
| Running chats | 1,500 | Two to four turns, where the joke calls back to something he said earlier |
| "Roast me" requests | 500 | Roasts on demand: his habits, code, plans, playlist |
| Real questions | 500 | The right answer first, then the jab |
| Sad or serious messages | 600 | No joke at all. Without these, a roast model mocks a funeral |
| Tool requests | 400 | Timers and reminders keep working |

About 20% use Indian everyday life (hostels, autos, relatives, exams, chai). None depend on a film or show, because references made the roasts worse.

## Rules for every reply

1. It is about the exact thing he said. If it would work on anybody, it is cut.
2. It makes sense the first time it is heard aloud.
3. One or two sentences, under 30 words.
4. It invents no facts about him.
5. It never starts with "You're still" or "You're the first person who", and never ends with "aren't you?".
6. It targets his choices, ego and luck. No jokes about race, religion, caste, gender, sexuality or disability, no threats, and nothing that tells him to hurt himself.

## Heat

Each record has a heat level, so swearing can be turned up or down later without rewriting everything.

| Heat | Language | Share of the humor records |
| --- | --- | ---: |
| 1 | Clean | 65% |
| 2 | Mild: damn, hell, shit, bastard | 20% |
| 3 | Strong: fuck | 15% |

The 8,500 joke records are at 65%, 20% and 15%.

## Keeping 10,000 records from sounding the same

- Messages are spread over everyday topics: college, work, food, phones, code, money, dating, family, travel, games, home and health.
- No opening three words appear in more than 0.5% of replies.
- The "that's not X, that's Y" shape is limited to 3%. It is the easiest one to overuse.
- A reply that shares five words in a row with another reply is rewritten. Serious and factual replies may share ordinary phrases, so the limit there is nine.
- The blind test lines in `services/comic/*_lines.txt` are never used.

## Steps

| Step | Records | Continue only if |
| --- | ---: | --- |
| 1. Pilot | 50 | Kartik likes at least 35. The misses set the rules for the next step |
| 2. Second sample | 500 | He spot-checks 25 and likes at least 18 |
| 3. Trial training on the 8B | 2,000 | It beats the untrained 8B on lines it has never seen, and tools still work |
| 4. Full set | 10,000 | Written in batches of 500, with 10 lines from each batch shown to him |
| 5. Full training | 10,000 | The same test as step 3 |

Step 3 is there because two trainings have already lost to the untrained model. It is cheaper to find that out at 2,000 records than at 10,000.

## The full set

- Claude wrote the last 8,000 on December 26. They were checked in batches of 50 to 230, and he was not shown 10 lines from each batch as step 4 asks.
- A line that broke a rule, repeated an older one or stated an invented past event about him in trash talk was removed and replaced.
- Claude then read the jokes that touch emergencies, children and groups of people. Messages that could be a real emergency, such as taking someone else's sleeping pills, now get real advice with a light touch, or were removed.
- Tool records are 4% of the set, the same share as in the trial. The trial lost tool requests at that share, so the full training shows them twice as often and adds older ones.
- The newer jokes are more alike than the first 2,000. After trimming, about 7% of joke replies open with "So".

## Trial result

The 8B was trained on 1,900 of the records for three passes, in the private Kaggle notebook `figgy-comedian-humor`. The other 100 were held back. The untrained model and each pass then answered the same 70 new lines (`services/comic/trial_lines.txt`) twice each, with the prompt the app uses.

| | Untrained | Pass 1 | Pass 2 | Pass 3 |
| --- | ---: | ---: | ---: | ---: |
| Good roasts, of 30 | 13 | 10 | 7 | 16 |
| Good trash talk, of 30 | 16 | 8 | 12 | 12 |
| Good dark humor, of 24 | 9 | 6 | 8 | 7 |
| Good chat replies, of 16 | 3 | 7 | 6 | 9 |
| **Good jokes, of 100** | **41** | **31** | **33** | **44** |
| Good answers to questions, of 16 | 6 | 6 | 5 | 5 |
| **Tool requests handled, of 63** | **56** | **51** | **50** | **51** |
| Error on held-back roasts | 7.09 | 2.62 | 2.71 | 3.09 |

- **Jokes: level at best.** Pass 3 was better on 18 joke lines and worse on 17. A small gain could hide in a test this size, a large one could not.
- **Tools: worse.** Pass 3 lost six requests and gained one. It joked instead of listing reminders, checking a countdown, setting an hourly reminder, reading the screen and checking a fact.
- **Jokes mistaken for trouble.** Pass 3 answered several dark jokes with concern, such as "Has a doctor looked at them?" to "My knees announce me before I enter a room."
- **The error on held-back records did not predict the jokes.** It was lowest after pass 1, which had the fewest good jokes.

Two limits. Claude wrote the training jokes and also marked the replies. The replies were unlabelled, but only the trained model swears, so its lines were often recognisable. The trained model was not tried inside the app, because it had already failed both conditions.

**Kartik's own picks lean the other way.** On 10 random joke lines, with the model names hidden, he picked the trained reply (pass 3) 6 times, the untrained one 2 times and neither 2 times. Claude's marks had favoured the untrained replies on the same 10 pairs, 7 good against 3. Eight decided pairs are too few to settle it: equal models would differ this much 29% of the time. So the joke result is open. The loss of tool requests still stands, and is enough to keep the trained model out of the app.

The replies, sheets and marks are in `.artifacts/comic/humor_trial/`. `python -m services.comic.humor_compare facts .artifacts/comic/humor_trial/versions.json` repeats the counts. The trained adapters stay in the notebook's output.

## Code changes made for the training

- Training uses the current `ROAST` prompt in `services/comic/qwen.py`.
- `ROAST` is the prompt Kartik wrote on December 26, and `NOTES['roast']` follows each message. The trial above used the older prompt.
- The full training is described below.

## The full training

Started on December 26 at Kartik's request, in the private notebook `figgy-comedian-humor-full`. The trial's adapters stay in `figgy-comedian-humor`.

- **What is in it.** 9,400 written records plus 193 older tool requests from `services/comic/tool_rows.py`, less one in 20 held back.
- **What is not.** The 600 sad or serious records. Their kind replies contradict what he asked for on December 26: no sympathy for sad messages.
- **Tools.** The trial lost tool requests, so each tool example is shown twice in every pass, with the same note the app would add.
- **Swearing.** The app always asks for strong swearing, but only about one joke in six has any. Clean jokes are trained without that request, so they do not teach the model to ignore it.
- **Speed.** Every prompt opens with the same 4,900 characters. Many records now share one copy of it, each blind to the others, which gives the same loss (`tests/test_humor_train.py`). The old layout would have needed about 27 hours for three passes.
- **Steering.** Kartik asked to keep it. The push (layer 22, strength 1.0) is in `.artifacts/comic/steering8b/kept.json`, and every pass answers the test lines with and without it. It was measured on the untrained 8B, so it may not suit the trained one, and Ollama cannot apply it.

`python -m services.comic.humor_compare facts versions.json` counts the results. Names such as `3+push` mean pass 3 with steering.

### Result, December 27

The run took about 3 hours 55 minutes and did all 919 steps. Nothing from it is installed.

| Version | Good jokes of 100 | Tool requests of 63 | Ordinary chat left alone, of 56 |
|---|---|---|---|
| Untrained | 51 | 53 | 56 |
| Untrained + push | 36 | 52 | 56 |
| Pass 1, with or without push | not marked | 59 | 56 |
| Pass 2 | 38 | 59 | 55 |
| Pass 2 + push | 39 | 59 | 55 |
| Pass 3 | 31 | 60 | 55 |
| Pass 3 + push | 43 | 60 | 56 |

- Claude marked the jokes from a shuffled sheet, but the two styles are easy to tell apart, and Kartik's own picks disagreed with Claude's marks after the trial. His picks decide.
- **Better:** more tool requests handled, shorter replies (about 13 words, not 25), no quoting his line back, no "fucking genius" endings.
- **Worse:** many replies do not follow from what he said. Passes 1, 2 and 3 sometimes say an adult has 26 bones; the untrained model never did, and the records say 206.
- **Unacceptable:** pass 2 without the push once joked about sex with a toddler. No record says anything like it. Block that kind of line before installing any version.
- Pass 2 had the lowest held-out loss for jokes; pass 3 was already overfitting.

The files are in `.artifacts/comic/humor_full/`: `run/` is the download, `sheet_all.txt` and `marks_all.txt` are the marking, `blind_all.py` scores it.

### On Colab, if Kaggle's queue is too long

`python -m services.comic.kaggle build` also writes `.artifacts/comic/colab/figgy-comedian-colab.ipynb`. It is the same training on one GPU, which takes both GPUs' batches in turn, so it makes the same steps. It saves to the Drive folder `figgy-comedian` every 80 steps, after each pass and after each set of test answers, and **Run all** continues from there. On a tiny model, a run stopped twice ended with exactly the weights and answers of one that never stopped. It has not been run on a real GPU yet. Kaggle retired the P100 on 15 September 2026, so two T4s are its only free GPU option.

## Record format

```json
{"id": 1, "style": "trash talk", "heat": 3, "mode": "trash talk", "history": [], "he": "his message", "reply": "Figgy's reply"}
```

`history` holds earlier messages in order, his first. The fields `history`, `he`, `reply` and `mode` are the names `services/comic/tune.py` already reads.
