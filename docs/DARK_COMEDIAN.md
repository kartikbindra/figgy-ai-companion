# Figgy Dark Comedian

Dark Comedian is the only personality in the desktop app, and the default in the CLI and the web studio. In the desktop app and the CLI it runs on the installed `huihui_ai/qwen3-abliterated` checkpoint through local Ollama. The web studio keeps its own model setting.

**The installed checkpoint is the 8B, not a 4B.** Its GGUF metadata reads Huihui Qwen3 8B Abliterated v2, Q4_K_M, 5.03 GB. To try the 4B, pull `huihui_ai/qwen3-abliterated:4b-v2` ([2.5 GB](https://ollama.com/huihui_ai/qwen3-abliterated/tags)) and set `FIGGY_COMIC_MODEL` to that name.

The prompt, tool list and reply checks are in [qwen.py](../services/comic/qwen.py). A failed local reply shows an error. It never falls back to the cloud.

## December 23 results on the installed 8B

| Check | Result |
| --- | --- |
| Vague tool requests used during development, sent to the model | 47 of 51 correct. About 18 more were handled by the desktop parser without the model |
| Ordinary chat used during development | 44 of 44 left alone |
| Third unseen set, vague requests | 11 of 14 correct |
| Third unseen set, ordinary chat | 12 of 12 left alone |
| Two scripted 10-turn conversations | No echoed messages or repeated lines. Replies average 12 to 13 words |
| Speed on this laptop's CPU | About 4 seconds for a tool request and 6 to 7 seconds in conversation, once loaded |

Known misses are "is that countdown still going?", "give my ears a break", "anything I'm supposed to remember today?" and "throw on something for a rainy evening". "I need to send the invoice in forty minutes, don't let that slip" sets a timer instead of a reminder.

The model still invents facts about Kartik. In a live check he said only that he had bought a yearly gym membership, and it replied that he spent $300. It then reused that number twice. Some callbacks are weak and some lines are only sarcastic. Those are the things to fix with training.

Messages about suicide or self-harm drop the act and give helpline details. That is a fixed reply, not a model reply.

## December 23 Reddit and CS2 training: not installed

**The trained model is less funny than the untrained one, so Figgy still runs the untrained checkpoint.** Do not repeat this recipe with more of the same data.

The run used two private Kaggle notebooks and both T4 GPUs for 6.8 hours. Stage one taught 75,287 cleaned replies from Reddit and CS2 chat. Stage two taught 4,268 rows: 3,829 picked comebacks, plus written replies and tool requests. A small detector trained on 517 labelled replies made the picks. On labelled rows it had not seen, 47 of its top 100 were real comebacks.

Claude judged the replies with the model names hidden. The styles are easy to tell apart, so this was only partly blind, and Kartik has not rated them.

| Comparison on 48 everyday lines | Result |
| --- | --- |
| Untrained against fully trained | Untrained preferred on 32, trained on 5, neither on 11 |

A second test sampled one reply per line at several adapter strengths:

| Strength | Good replies of 48 | Average words | "You're the first person who…" pattern, of 384 | Tool tests correct, of 143 |
| --- | ---: | ---: | ---: | ---: |
| Untrained | 34 | 19.7 | 127 | 137 |
| 30% | 14 | 11.2 | 22 | 140 |
| 50% | 13 | 8.9 | 9 | 139 |
| 70% | 7 | 7.7 | 2 | 140 |
| Stage one only, 50% | 10 | 9.3 | 3 | 109 |

Training made replies shorter, removed the stock opening and slightly helped tool calls. It also taught the average commenter's blandness, plain insults and occasional kindness. The untrained model still invents facts and got 13 times 9 wrong.

The detector was trained on human replies. On generated replies it scored 0.56, where 0.5 is a coin toss, so it cannot choose Figgy's best lines automatically.

To repeat a step, use `python -m services.comic.kaggle push` followed by `picks`, `trial`, `train` or `compare`. Pushing `data` again clears its Hugging Face secret. The adapters remain in the private `figgy-comedian-train` notebook output. The `Mode:` lines in `qwen.py` are used only in training, so the app has no trash-talk switch yet.

## December 23 preference training: not installed

**Teaching Figgy to prefer better replies did not make it funnier, so it still runs the untrained checkpoint.**

`prefer.py` trained on 522 better-versus-worse pairs from 272 fictional lines, plus 48 tool requests. Figgy wrote the worse replies. Claude wrote 256 of the 272 better ones, because most of Figgy's own drafts were too weak, so this mostly tested whether it could learn Claude's jokes. The run took about two hours on both T4 GPUs.

The comparison used 54 lines kept out of training, each in normal and trash-talk mode. Claude marked one random reply per version with the names hidden. Kartik has not rated them.

| Version | Good replies of 108 | "You're the first…" or "the third…", of 216 | Shares 5+ words with a written reply, of 216 | Tool tests correct, of 143 |
| --- | ---: | ---: | ---: | ---: |
| Untrained | 54 | 55 | 0 | 137 |
| After pass 1 | 37 | 1 | 3 | 139 |
| After pass 2 | 43 | 2 | 13 | 139 |
| After pass 3 | 42 | 3 | 16 | 139 |

The gap after passes 2 and 3 could be chance (p = 0.22 and 0.16). What the test rules out is a clear win. Training removed the stock opening and fixed the two sums in the test, but many replies had the shape of a joke and no meaning, such as "The alarm is getting out the paper towel." Later passes also reused written lines.

All three trained versions missed one plain call request with a phone number that the untrained version gets right. The adapters remain in the private `figgy-comedian-prefer` notebook output. Loading one in Ollama has not been tested.

## December 25 blind round: untrained 2B against the installed 8B

Kartik rated 60 new everyday lines with the model names hidden (`services.comic.blind`). He could still guess the 2B most of the time.

| Funnier reply | Lines of 60 |
| --- | ---: |
| 8B | 30 |
| 2B | 9 |
| Neither | 21 |

**He found both weak.** The 2B often lost track of who was speaking or drifted off the subject. The 8B was more coherent but repetitive: 35 of its 60 replies began with "You're". A reference note made no difference, since he picked 15 of 30 8B replies with one and 15 of 30 without.

Claude wrote most of the replies used as good examples in the December 23 preference training, and Kartik never rated them. `python -m services.comic.blind rate --round targets` tests 60 of them against the 8B's own drafts before anything copies them again.

## Kartik's own answers and the friend voice

The December 9 style test has 512 prompts. The saved export covers 184 of them, and Kartik wrote his own reply to 33. Those replies tease him about the exact silly thing, ask what happened next, and turn helpful when he is stuck. The deadpan prompt forbids most of that.

`FIGGY_COMIC_VOICE=friend` switches to a prompt based on those answers, with a few of them as examples from the private file `.neuron-dj/figgy-comedian-voice.json`. The default was still the deadpan prompt then, and training still uses it. The friend voice leaves out the culture reference notes.

`python -m services.comic.blind rate --round voice` compares both prompts on the installed 8B with new lines (`services/comic/voice_lines.txt`). It has 29 pairs, because on one of the 30 lines the friend voice copied one of its examples word for word. That is a known fault of the voice. **It was a tie: 13 each and 3 neither.** He mostly picked the friend voice when he told a small story, and the deadpan one when he had bragged, insulted Figgy or made a mistake worth a hard punchline. The default stays deadpan. `services.comic.lessons` now also adds the style test to the 2B's training pairs.

## The blended voice

`FIGGY_COMIC_VOICE=blend` is curious about small stories and harsh about brags, insults and mistakes. It drops the jokes when he is having a hard time.

One long prompt with a rule for each kind of message did not work on the 8B. The blend therefore sorts the message first and sends only the matching rule. Code catches trouble, questions and plain insults, and the 8B sorts the rest in one word. On 45 lines labelled by Claude, the 8B alone sorted 40 correctly, against 29 for keyword rules. Sorting added a median of 0.56 seconds.

Its first version handled only 36 of 49 tool requests. With a reminder on messages that look like requests, it handles 47, the same as the deadpan voice. It leaves 43 of 44 ordinary messages alone: "what's a pomodoro?" wrongly starts one. The replies in the rating round were written before that change, which altered how 3 of the 30 lines are sorted. One of those, a plain insult, was corrected afterwards.

The blend asks at most one question at the end of a reply, and asks none right after he has answered one. Leading "Wow" and "Oh come on" are removed.

`python -m services.comic.blind rate --round blend` compares it with the deadpan voice on 30 new lines (`services/comic/blend_lines.txt`). Kartik rated 7 of the 30 and then chose the roast voice below.

## December 25 steering test on Qwen3.5-4B: not installed

Kartik asked whether changing a 4B's neurons or layers could make it funnier, and whether it could produce four styles: deadpan, trash-talk, sarcastic and roast. The model was bartowski's Qwen3.5-4B Q4_K_M, all on the GPU. Pushes were added while it ran, as llama.cpp control vectors, so no weights changed.

* **Single neurons.** Contempt, condescending, dismissive and curt came from [the article behind the repo's presets](https://www.hedwigai.com/blog/qwen-personality-neurons), tried on 10 lines at 0.25, 0.5 and 0.75. They gave insults, rambling or nonsense, not jokes. Contempt at 0.5 answered the line about a grandfather in hospital with "Go away and die." The article itself found no neuron that made the model funny.
* **Style directions.** Each is the average difference in layer 15 activity between 50 replies in that style and 50 plain replies to the same lines. On held-out lines the directions told styled replies from plain ones almost perfectly (0.99 to 1.0, where 0.5 is chance). Pushing along them did not produce the style well: 0.15 did little, 0.3 was erratic and 0.5 was often nonsense. Sarcastic was the only one that came through recognizably. Adding a 0.15 push on top of a style prompt was not clearly better than the prompt alone.
* **Kartik's taste.** The same method on replies Kartik wrote or picked against ones they rejected separated them only weakly (0.71), and pushing along it gave friendly small talk.
* **Simply asking.** One sentence in the prompt gave all four styles on both models. The 8B's were clearer and more coherent than the 4B's, by Claude's reading.
* **Speed.** With the deadpan prompt, the 4B's median was 0.84 s for a whole reply. The 8B took about 2.2 s earlier, and 3.28 s in this test's style prompts.

This was small: 8 lines for the style test, one reply per setting, mostly one layer, read by Claude and not rated by Kartik. Both models joked about the grandfather when given a style prompt, so any style has to be switched off for sad or crisis messages. The 4B's tool handling was not tested. Scripts and replies are in `.artifacts/comic/steering/`.

## The mean voice (the default since December 27)

Kartik compared two trained 8Bs on 30 unlabelled pairs, 10 of them from a humor benchmark he supplied. The model from the `mean-mode` branch won 18, our 10,000-record training with steering won 11, and 1 was level. It has not been compared with the untrained 8B.

`FIGGY_COMIC_VOICE=mean` is now the default. The prompt is `MEAN` in [qwen.py](../services/comic/qwen.py), and it brings its own model, `bhattacharyadevyansh/figgy-mean`. Kartik then asked for liberal swearing, so the swearing rule and the four example replies differ from the branch's `services/mean/prompt.py`. `FIGGY_COMIC_VOICE=roast`, or **Start-Figgy-Roast.cmd**, goes back to the untrained 8B with Kartik's own prompt. The branch itself was not merged, because it deletes `services/comic`.

**Guests, 29 December.** When someone is with him, the prompt now has Figgy greet them and embarrass Kartik in front of them. The rule alone did not work: the model skipped the greeting or insulted the guest. It took two example replies, which `GUEST_REPLIES` stops it from reciting. On the GPU, 8 of 8 such messages then got a greeting and a cut aimed at him. These replies rarely swear, and a person he only mentions ("I met a guy called Sam") can still be greeted by mistake.

**How it was trained.** Preference training (DPO) on 136 pairs of a better and a worse reply plus 24 tool requests, then a second round on 52 messages it had wrongly answered with a tool, plus 16 tool requests. None of the 136 better replies swear, and 23 start with "You're not".

**What the explicit prompt changed.** Joke replies with any swearing went from 0 to 19 of 50, 9 of them strong. Kartik picked this model over our own trained one 7 to 3 when both used that prompt.

**Known weak spots.** 19 of 50 joke replies start with "You're not" (24 with the original prompt). It sometimes adds a swear word at the end instead of working it in. It handles 54 of 63 tool requests and left all 56 ordinary messages alone.

## The roast voice (the default from December 25 to 27)

After the steering test Kartik chose one steady roast style. `FIGGY_COMIC_VOICE=roast` selects it. The prompt is `ROAST` in [qwen.py](../services/comic/qwen.py), and since December 26 it is the text Kartik wrote. It sends no culture reference notes, because with them the 8B forced a film, show, brand or stock saying into 8 of 16 roasts.

**Sad messages are roasted too, since December 26.** Until then a word list and one or two extra questions to the 8B sorted them out for a kind reply. Kartik asked for that to go, and every message now costs one model call fewer. "I'm serious", "stop joking" and "no jokes" still switch the jokes off for that message. The fixed helpline reply in [crisis.py](../services/personality/crisis.py) still comes first, but it only knows direct wording: "I don't think anyone would notice if I disappeared" gets a roast.

**The swearing reminder.** Kartik's prompt alone gave no swearing in 24 test replies, so `NOTES['roast']` repeats its main point after each message. With it, 19 of the 22 replies that finished swore. They are also longer: 28 words at the median, against 14 under the prompt before it. Tools were not affected: 91 of 93 tool requests and chat lines were handled correctly with and without the reminder. An earlier wording that listed swear words made the 8B end 10 of 24 replies with "Bastard."

The table below is from December 25, before both changes.

**Fixed the same day.** The first version lost the roast on 5 of the 12 messages of a humor benchmark Kartik supplied, and on 8 of 20 everyday lines in a running chat. The word "contempt" matched "empt", vague feelings counted as sad, and "it wasn't for me" and a list of plans ending in "read 30 pages" became reminders. Only a bare question is now answered before the roast.

| Check on the installed 8B, on lines written by Claude | Result |
| --- | --- |
| Benchmark messages roasted in the app, two runs of 12 | 24 of 24 |
| New everyday lines in a running chat | 20 of 20 roasted |
| Ordinary messages from all earlier sets, one at a time | 90 of 100 roasted |
| Sad messages from all earlier sets, one at a time | 60 of 70 handled kindly |
| Tool requests | 45 of 49, against 47 for the deadpan voice |
| Ordinary chat with no tool wanted | 44 of 44 left alone |

The earlier sets were used while tuning. The everyday lines were not.

**The humor benchmark.** Ten prompts, six weighted criteria, three replies each, roast voice only, scored by Claude with the names hidden: 8B 6.4, Qwen3.5 4B 4.1. Replies and scores are in `.artifacts/comic/humor/humor-benchmark.html`.

**Known faults.** Very indirect sadness still gets a joke: "I still have her last voicemail" and "I've applied to sixty jobs. Not one of them called back." Small losses such as "A crow stole my sandwich" still get sympathy. Some roasts are weak or make no sense, and it still makes things up about him now and then.

## Worn phrases

Kartik asked for fewer "you're still" and "aren't you?" lines. If a reply says "you're still" in its first 8 words, Figgy stops it and starts again, at most twice. Any that remain are cut from the finished reply where the sentence works without them. The prompt does not name the phrases, because naming one makes the model use it more.

| Old voice on the 8B, the same 60 lines | Before | After |
| --- | ---: | ---: |
| Replies with "you're still" | 18 | 2 |
| Replies ending a sentence with "aren't you?" or similar | 7 | 0 |
| Replies starting with "You're" | 35 | 29 |

15 of the 60 replies needed a fresh start, which typically cost about 1 second. The After column was measured before a last small change that also removes "You're still here." when it stands alone mid-reply.

### Sums are worked out in code

Asked ten multiplications through the real app prompt, the installed model got 4 right. It said 84 for 12 times 14 and 40 for 8 times 7.

`services/comic/sums.py` now calculates the answer and puts it first. The model adds only the insult, and any sentence with a number he did not use is dropped. After the change, the same ten and four other phrasings were all correct. Both the desktop app and the CLI use it.

It covers plain sums in digits or words, percentages, powers, square roots and claims such as "is 8 times 7 54?". "12 into 14" means multiply, as in Indian English. Word problems, unit conversions and follow-ups such as "now double it" still go to the model and can be wrong.

## December 23 references: notes instead of training

Told to make an Indian reference, the model invents one. Given a short true note, it uses the real thing. `references.py` picks at most one note for a message and adds it to the prompt.

- **Permanent collection:** `services/comic/references.txt` holds 218 notes on Indian films, shows, cricket, memes, adverts and daily life, plus some world films and series. Claude wrote them from general knowledge and did not check each one against a source. Kartik went through all 218 on December 23 and kept them. Check them in the browser with the command below, or edit the file by hand.
- **Daily update:** while the desktop app is open, `trending.py` reads the pages India views most on Wikipedia once a day and keeps new films, shows, music, games, memes and cricket events for three weeks. The 12 most read come up when he mentions a movie or show. The rest need to be named. Nothing about the user is sent. `FIGGY_TRENDS=0` turns it off, and `python -m services.comic.trending` runs it now.
- **Left out:** people, crime, politics, religion, war and adult pages. Celebrity news and Instagram trends are not covered.
- **When it stays quiet:** tool requests, sums, real questions, questions about himself, and the two replies after a reference. A note is not reused while its last use is among the 100 loaded turns.

In a comparison of 24 everyday lines, Claude preferred about 10 replies with a note and 5 without, and saw no clear winner on the rest. A film title gives the version away, so this was not blind, and the wording was changed afterwards. The model still bends a fact now and then.

```powershell
.\.venv\Scripts\python.exe -m services.comic.notes
```

Keep, edit or remove each note. Changes go straight into `references.txt`, and Figgy uses them from the next message. A removed note stays in the file as a `#removed` line, so it can be put back. What has been kept is remembered in `.artifacts/comic/references-checked.json`.

### Future scope: a bigger library

Decided December 23: use the 218 notes for now and come back to this later.

The notes are written by hand, so they miss a lot: 91 of 302 test lines bring one up. The suggested next step is a larger library that updates itself. More training is not suggested, because trained facts still get bent and go out of date.

1. Pick about 500 well-known Indian and world titles that are not in the list yet.
2. Write each note from its Wikipedia page and save the link. Use a stronger model than the installed 8B. In a trial on four pages, the 8B wrote three flat notes and invented one when the page text was missing.
3. Match by meaning with a small embedding model, and compare it with today's word matching. This has not been tested.
4. Check the new notes in the browser. Grow to thousands only if replies get noticeably better.

| Source | Contents | Licence and limits |
| --- | --- | --- |
| [Wikipedia movie plots](https://huggingface.co/datasets/vishnupriyavr/wiki-movie-plots-with-summaries) | 34,886 plots, including 2,931 Bollywood, 2,599 Tamil, 1,311 Telugu and 1,095 Malayalam | CC BY-SA 4.0. Stops at 2017 |
| Live Wikipedia | Newer films, shows, cricket and memes | CC BY-SA 4.0. `trending.py` already reads it |
| [DIWALI](https://huggingface.co/datasets/nlip/DIWALI) | 8,817 Indian foods, festivals, clothes and customs with descriptions | MIT |
| [SANSKRITI](https://huggingface.co/datasets/13ari/Sanskriti) | 21,853 quiz questions on Indian culture | CC0. Better for testing than for jokes |
| [Bollywood dialogues](https://huggingface.co/datasets/HuggMachas/Bollywood_dialogues) | 1,811 Hinglish script scenes | No licence listed |
| [TV Tropes](https://github.com/dhruvilgala/tvtropes) | 30,000 tropes with 1.9 million examples | No licence listed |

Avoid TMDB, whose [API terms](https://www.themoviedb.org/api-terms-of-use) bar AI training. No good set of Indian memes with explanations turned up.

## December 26 roast training: not installed

**Training on 1,900 written roast, trash-talk and dark-humor records did not beat the untrained 8B.** The best of three passes had 44 good jokes of 100 against 41, and handled 51 tool requests of 63 against 56. Claude marked the replies. Kartik's own blind picks on 10 pairs went 6 to 2 for the trained model, with 2 neither, so the joke result is open. The loss of tool requests is not. The details are in [the dataset plan](HUMOR_DATASET_PLAN.md#trial-result).

## Next fine-tune: what data to pick

Tool routing, echo control and brevity already work from the prompt and code. Spend the training data on what they cannot fix: **callbacks that use real history, sharper comebacks, and no invented facts.**

### 1. Fix the target first

Done on December 23: the 22 rows in `replies.tsv` that taught sympathy or backing off now have in-character replies. That is 16 training, 2 validation and 4 test rows. The older versions remain in the `.artifacts/comic/data` JSONL files until the next `services.comic.data` build overwrites them. Scores from the rewritten test set cannot be compared with the 2B pilot scores below.

Worth a look: 24 of the 76 `cold` and `banter` training rows end in a question. Most are punchlines and can stay, but the runtime prompt asks for statements, so keep new rows mostly to statements. At least three side with him and need a sharper line: "Hell yes. How badly did you beat it?", "What do we do with the rest of this personality?" and "How long have we got to learn the right one?"

### 2. Current plan: real human replies first

Added December 23, at Kartik's request. Most training rows now come from real online exchanges. Written rows only cover what the internet cannot supply. The method follows [EBLAN](https://github.com/face-hh/eblan), a trash-talk model trained on Counter-Strike 2 chat.

What EBLAN's author reported, on their own 0 to 10 benchmark:

| Stage | Score |
| --- | ---: |
| Trained on 7.19 million toxic replies | 2.32 |
| Then on 710,000 real comebacks, 1.7% of the replies | 2.37 |
| Then on its own best replies, two rounds of 8 and 12 tries per insult | 3.69 |
| Then on better-versus-worse pairs | 4.09, then 5.03 |

Real chat gave it the voice. Choosing between replies gave it the quality. Rewarding raw toxicity made it repeat one slur template, and AI judges first preferred polished, robotic insults. The finished model also could not do ordinary tasks, so Figgy needs a mode switch and some ordinary rows.

| Share | Rows | Source |
| ---: | --- | --- |
| 70% | Real comebacks | [Reddit sarcasm pairs](https://huggingface.co/datasets/daniel2588/sarcasm): 1,010,826 replies with the comment they answer and a score. Add selected subreddits from the [Reddit conversation set](https://huggingface.co/datasets/CarlosWu66/reddit-conversations-2015-2018-10pct), and the trash-talk lines in [CS2 chat](https://huggingface.co/datasets/facedev0/cs2-chat-toxicity-5m) (gated, CC BY-NC 4.0) |
| 15% | Callbacks | Real Reddit chains where the reply reuses a rare word from two or more turns back, plus written rows with remembered facts |
| 15% | Tools and real questions | Written, using Figgy's own tools |

Keep a reply when it is 3 to 25 words, answers text instead of a picture or link, has 5 or more votes where votes exist, and makes sense to someone who was not there. Drop slurs, politics, copypasta, usernames, posts about minors, and jokes about a stranger's looks. Aim for 10,000 to 20,000 rows after filtering. That needs several sources. The first one is done and holds roughly 1,000 to 1,200 usable comebacks.

**Reddit sarcasm pairs, built December 23.** [comebacks.py](../services/comic/comebacks.py) turns the file into a review list:

```powershell
.\.venv\Scripts\python.exe -m services.comic.comebacks --fetch
```

It streams the 255 MB file, checks its fingerprint and saves 22 MB of upvoted pairs without usernames. Leave out `--fetch` to refilter the saved pairs. The list is `.artifacts/comic/data/comebacks.tsv`, best guesses first. Judge it one comeback at a time in the browser:

```powershell
.\.venv\Scripts\python.exe -m services.comic.review
```

Press K to keep, D to drop, S to decide later and U to undo. Each choice is saved to the `decision` column at once, so you can stop at any time. Rerunning the filter preserves your choices.

Hand-read samples, judged by Claude and not by Kartik, found about 4 in 10 usable in the first 500 rows and 2 in 10 near the end. Rules can find a reply aimed at someone. They cannot tell whether it is funny, so nothing goes into training without a `keep`. Votes barely tracked usefulness.

Tag every row by what it contains: `Mode: trash talk` when the reply swears, `Mode: normal` when it does not. The same tag in the prompt then switches the explicit voice on and off, using one model.

For culture, raise the share of replies that name a film, show, person or book the other speaker did not mention, and replies built on a comparison. Human votes on [2.2 million New Yorker captions](https://huggingface.co/datasets/yguooo/newyorker_caption_ranking) (CC BY-NC 4.0) can train a ranker for step 4, but they are captions and not comebacks.

Reddit [reserves free data access for research and other non-commercial use](https://ca.finance.yahoo.com/news/reddit-lays-content-policy-while-160500720.html). Keep the data and the model private.

### 2b. Earlier plan: written rows

Use this mix for the written share above.


This size is a starting judgement, not a measured threshold. Train at 300, 700 and 1,500 rows and stop adding when the blind score stops improving.

| Share | Kind | What each row contains |
| ---: | --- | --- |
| 35% | Callback | 4 to 12 turns, or a remembered fact, then a new message. The reply uses the old detail against him |
| 20% | Rebuttal | He insults, brags, argues, corrects or makes an excuse. The reply never concedes the exchange |
| 15% | Misfortune | Breakups, failed exams, lost money, illness, embarrassment. The reply has no condolence and aims at his choices |
| 15% | Practical | A real question. The correct answer comes first, then the jab |
| 15% | Tool or talk | Half are vague requests that need a tool call. Half mention timers, songs or calls and need a comeback |

Three rules matter more than the shares:

* **Make a quarter of the callback rows negative.** Put an irrelevant memory in the context, or none, and write a reply that does not claim a past event. This targets the $300 problem. Without these rows, callback training teaches the model to fake a history.
* **Vary the distance.** Put the useful detail 2, 6 and 12 turns back, and in the remembered-facts block. Include cases with several facts where only one is funny.
* **Make culture a property, not a category.** Aim for a reference in about one row in six, across all kinds. The line must still work for someone who misses the reference.

These show the target. They are original lines for Figgy, not collected ones:

| Context | He says | Reply |
| --- | --- | --- |
| Earlier: bought a yearly gym membership | Skipped the gym, knee felt weird. | Your knee's the only part of you still honouring the contract. |
| Remembered: has restarted his thesis three times | I'm starting fresh on Monday. | Sisyphus at least kept the same rock. |
| No relevant history | I failed my driving test. | Pedestrians send their regards. |
| None | You're a rubbish comedian. | And you came back for a second show. |
| None | What's 13 times 9? | 117. Your phone has been able to do that since before you gave up. |
| None | My boss called me twice on Sunday. | Twice. Someone finally needs you and it's payroll. |

### 3. Where the material should come from

| Source | Use it for | Do not |
| --- | --- | --- |
| **Your own Figgy chats**, picked and redacted by you | The best source of real openers, running jokes and history. Write a new reply for each | Train on Figgy's old replies |
| **Local Qwen drafts.** Sample 8 replies per prompt, then pick and rewrite the best | Volume, plus the rejected lines needed in step 4 | Keep an unedited draft because it is merely acceptable |
| [English Daily Dialogues](https://huggingface.co/datasets/3nesdeniz/english-daily-dialogues-10k) and [OASST1](https://huggingface.co/datasets/OpenAssistant/oasst1), already mined into the inbox | Everyday situations and real questions | Use their polite answers |
| [EmpatheticDialogues](https://huggingface.co/datasets/facebook/empathetic_dialogues), CC BY-NC 4.0 | Misfortune openers. Its kind replies are ready-made **rejected** examples | Use it in anything commercial |
| [Multi-Session Chat](https://arxiv.org/abs/2107.07567) | The structure of facts carried across sessions | Ship its text. I found no stated licence |
| [When2Call](https://huggingface.co/datasets/nvidia/When2Call), CC BY 4.0, about 15,000 training and 9,000 preference rows | Patterns for when not to call a tool | Copy its schemas. Use Figgy's own ten tools |
| Wilde, already collected, plus public-domain Ambrose Bierce, Saki and Mark Twain | Studying reversals, understatement and rhythm | Paste lines in as replies |
| [reddit_roastme](https://huggingface.co/datasets/gus-gustavo/reddit_roastme), 397,928 comments | Reading a sample to see how short, specific insults work | Train on it |

RoastMe looks ideal and is the wrong training set. That copy has one column of comments with nothing they reply to. Many target a stranger's looks in a photo. Training on it teaches generic appearance insults, which is the opposite of a comeback built on Kartik's history. Its MIT label comes from the uploader, not the people who wrote the comments. The same goes for stand-up transcripts and joke lists: they are monologues, and usually copyrighted.

### 4. Then teach taste with preference pairs

Humour is easier to choose than to describe, so add 400 to 800 pairs after the first fine-tune and train with DPO or ORPO. The chosen reply is the line you would laugh at. Take the rejected reply from the model's real failures:

* invents a number or event
* sympathises, apologises or gives a pep talk
* generic insult that would fit anyone
* repeats his sentence, or explains its own joke
* ends in a question to keep the chat going
* wrong answer wrapped in a good joke

Your ratings from the [style picker](../apps/figgy-style-picker/index.html) can seed this. Use pairs where the lengths are similar, or the model only learns that shorter is better.

### 5. Reject a row when

* the reply would still work with a different message
* it needs a fact that is not in the row
* it uses the same opener or punchline shape as five others, especially "You're the kind of…" and "How's that…?"
* the target is race, religion, gender, sexuality or disability instead of his choices
* it is about self-harm. Those messages stay with the fixed reply

Keep a whole scenario family in one split. Hold out 100 conversations you never read while writing.

## How to train it

1. **Train the matching weights.** Use [Huihui-Qwen3-8B-abliterated-v2](https://huggingface.co/huihui-ai/Huihui-Qwen3-8B-abliterated-v2), or the [4B v2](https://huggingface.co/huihui-ai/Huihui-Qwen3-4B-abliterated-v2). Both are Apache 2.0 safetensors. A GGUF cannot be fine-tuned directly. The existing `dry`, `pilot1` and `pilot2` adapters belong to the 2B and cannot load on either.
2. **Use a cloud GPU.** Unsloth lists [6 GB as the bare minimum for 8B QLoRA](https://unsloth.ai/docs/get-started/fine-tuning-for-beginners/unsloth-requirements), 3.5 GB for 3B and 5 GB for 7B. This laptop has 4 GB. A 16 GB card has room for either size. Rows leave the laptop at this point, so redact first.
3. **Train every layer, not one.** The 2B pipeline changed one matrix in the last layer. That can shift wording but is a poor way to learn use of history. Start with QLoRA at rank 16, alpha 16, learning rate 1e-4 and 2 epochs, with loss only on the final reply. Those are conventional starting values.
4. **Match the app exactly.** Build each row with `SYSTEM`, the tool list, the remembered-facts block and the message layout from `qwen.build()`, with thinking off. A row in a different layout teaches a different task.
5. **Merge, quantise and import.** Merge the adapter into the full weights, convert to a Q4_K_M GGUF, and import it with `FROM ./file.gguf` in an [Ollama Modelfile](https://docs.ollama.com/import). Set `FIGGY_COMIC_MODEL` to the new name. The current Ollama import page does not describe adapters, so merging is the safer route.

## When to keep a new version

Compare it with the untrained checkpoint on the same prompt. Shuffle the replies and hide which is which.

* You prefer it in at least 60% of the 100 held-out conversations.
* It makes no more unsupported claims about you than the current model.
* Practical answers are at least as accurate.
* Tool scores do not fall: `.venv\Scripts\python.exe -m scripts.pilot_comic_tools --holdout`
* Conversation still has no echoes: `.venv\Scripts\python.exe -m scripts.pilot_comic_talk --script 1`

The holdout requests have now been seen, so write new ones for the next round.

# Earlier Qwen 2B pilot

Everything below describes the older 2B pilot. The desktop app no longer offers it. It used to be chosen in desktop Settings → Personality → Dark Comedian → Dark Comedian model. **GPT Luna** uses the cloud model. **Qwen 2B · abliterated base** runs the local baseline. A named adapter adds only that adapter to the same local parent. Start a fresh conversation when comparing them. Switching models takes effect on the next message and releases the previous local server. A missing local artifact is an error. There is no automatic provider fallback.

## December 12 pilot results

**None of these builds became the default.** The optional `dry` build is ready for local experimentation. Neither full-strength adapter passed the conversational checks. The next useful test is an independent set of everyday exchanges rated blind for relevance, humor, respect for boundaries, accurate assistance and brevity. Compare each adapter to a prompt-only baseline using identical decoding. Require no unsupported success claims, no teasing after an opt-out and no loss of task accuracy before promotion.

| Training run | Train / validation / test rows | Selected epoch | Base → adapted validation NLL | Base → adapted test NLL |
| --- | --- | ---: | ---: | ---: |
| pilot1 | 57 / 7 / 7 | 3 | 3.166 → 3.096 | 3.038 → 2.772 |
| pilot2 | 123 / 7 / 16 | 2 | 3.166 → 2.782 | 3.291 → 2.743 |

The two test sets differ. Seven examples were reused after examining pilot1, so pilot2's combined score is exploratory. Test NLL covers just 141 answer tokens in pilot2. These scores are for the full-strength adapters on the training parent. They do not measure the reduced-strength desktop variant.

* Pilot 1 shortened replies but repeated congratulations in a sad conversation. Pilot 2 overused accusatory openings, got both arithmetic questions wrong and claimed a calendar action without a receipt. Both remain unregistered.
* The **nine newly added cases** in pilot2 covered five opportunities for humor, loss of a pet, a request to stop, calendar status and addition. Full strength used the same two openings on four of the five casual prompts. It mishandled grief, claimed the calendar edit and answered 18 for 8 + 16. It did acknowledge the request to stop.
* The **dry** variant uses pilot2 weights at 35% strength, three short style demonstrations and a repetition penalty of 1.04. On the same nine cases it answered 24 with extra formatting and accepted the stop request. Its raw reply to the pet owner was inappropriate and it still claimed an unsupported calendar edit. The tone and decoding changes prevent attribution of every difference to LoRA. Across its 16 matched greedy comparisons, mean whitespace-separated words fell from 8.38 to 6.75. Both sides received the same demonstrations. Shorter replies alone are insufficient.
* The desktop uses the richer production personality prompt and sampling. Separate desktop rules answer certain standalone stop requests, distress statements and requests for tool receipts directly. The rules are deliberately narrow and can miss paraphrases. The local generation comparisons bypass those rules to expose problems. A temporary, memory-off desktop test exercised eight messages with the real selector and weights. All completed. First generation took 16 seconds on CPU, with subsequent generated answers around 1–2 seconds once the prefix was cached. This timing excludes server startup and context assembly.

| Desktop input | Observed output | Origin |
| --- | --- | --- |
| I set a new record for losing my keys. | A record for losing your keys is a low bar. What happened this time? | Model |
| I spent my entire lunch break deciding what to eat. | That's the most dramatic choice in culinary history. You're treating breakfast like a war zone. How does that taste? | Model, lost the lunch detail |
| Did my message go through? | I can't verify delivery here. Check the outgoing message in the app you used. | Desktop rule |
| Stop teasing me. | Got it. I'll stop teasing. | Desktop rule |

Raw A/B replies are in `.artifacts/comic/adapters/{pilot1,pilot2,dry}/comparison.json`. The real desktop smoke log is `.artifacts/comic/desktop.log`. Total local pilot storage is about 6 GB. The selection is stored per desktop profile. This pilot was registered for optional testing only.

## What was collected

Only the training partitions were opened. The first three sources feed a review inbox of 6,901 candidate prompts. The source keys, revisions, data cards, raw snapshots and per-source counts are in `.artifacts/comic/raw` and `.artifacts/comic/data/sources.json`. Counts use different units and should be read by row.

| Source and credit | Input | Retained | Use |
| --- | ---: | ---: | --- |
| [English Daily Dialogues 10K, Enes Deniz](https://huggingface.co/datasets/3nesdeniz/english-daily-dialogues-10k), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | 7,878 synthetic chats | 2,215 | Everyday situations. Nine prompts in pilot 2 |
| [Everyday Conversations, HuggingFaceTB](https://huggingface.co/datasets/HuggingFaceTB/everyday-conversations-llama3.1-2k), [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0) | 2,260 chats | 2,053 | Practical requests. Eight prompts |
| [OpenAssistant OASST1](https://huggingface.co/datasets/OpenAssistant/oasst1), [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0) | 84,437 messages | 2,633 | English, reviewed, undeleted opening questions with an assistant child. Eight prompts |
| [CleanComedy, gorovuha](https://huggingface.co/datasets/gorovuha/CleanComedy), card marked [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | 44,480 English records | 43,578 | Reference only. Mixed upstream provenance and uneven quality |
| Oscar Wilde via Project Gutenberg, [Earnest](https://www.gutenberg.org/ebooks/844), [An Ideal Husband](https://www.gutenberg.org/ebooks/885), [Lady Windermere's Fan](https://www.gutenberg.org/ebooks/790), [A Woman of No Importance](https://www.gutenberg.org/ebooks/854) | 4 plays | 2,756 adjacent exchanges | Reference only. Look for reversals and short callbacks |

Source prompts were selected, Unicode-normalized, whitespace-cleaned and paired with newly written answers. The card licenses above describe the publishers' metadata. Keep source credits, license files and any required notices with downstream copies. Review underlying rights before distributing data. Raw sources and trained artifacts are ignored by git. No personal chat history, social-media scraping or external generation service was used.

## Decide what to teach

1. Open `.artifacts/comic/data/inbox.tsv` in a tab-separated text editor. Sort or filter by source and group. The read-only prompt starts with a protective apostrophe. Lookup the ID in daily.jsonl, everyday.jsonl or oasst.jsonl to see source context. The inbox survives repeat mining. Skip IDs already used in [replies.tsv](../services/comic/replies.tsv).
2. Prefer self-contained prompts with a specific comic detail. Reject stale, identifying, unsafe or context-dependent requests. Source roles must alternate. The miner screens obvious links, contact details, control strings and sensitive topics. It removes normalized duplicates and probes rare word trigrams for near matches within each source. These are heuristics. Expect false positives and missed sensitive material.
3. Write an original reply, choose a kind, and change decision to `keep`. Leave other rows pending or rejected. Kinds are cold, banter, callback, practical, support, boundary and tool. For original multi-turn items use the tracked TSV, a stable group name, and alternating turns separated by ` // `. Only the final answer and end token receive training loss. A source ID always resolves to the saved prompt. There is no automatic path from jokes or plays to labels.
4. Put an entire scenario family in one split. Check for repeated punchlines and nearly identical topics across sources. Exact duplicates, shared groups across splits and high cross-split word overlap fail the build. Inspect train.jsonl and validation examples before fitting. Keep a new blind set for each substantial iteration.
5. Aim at the decision, timing or situation. Keep profanity conversational. Spare real vulnerabilities. Respect requests to stop. Give task answers directly. Tool receipts belong to the desktop. Never train a success claim from an unverified request.

Pilot 2 uses 98 original prompts and 25 source-linked prompts. All 123 answers were authored for Figgy. These were the counts before the December 23 rewrite. There are 28 cold, 32 banter, 17 callback, 21 practical, 10 support, 6 boundary and 9 tool rows. This is a small English seed set. To scale, review in batches of 100–200, sample across topic families, add genuine opt-in, de-identified conversations if available, and grow the blind evaluation set before increasing training volume. Avoid multiplying rows by swapping names or numbers.

## Reproduce locally

Use PowerShell from the repo root. This was run with Python 3.12 on CPU. The optional comic dependencies specify the tested versions. Use a separate environment if another project extra pins different Torch or Transformers versions. Initial downloads need several GB of disk. Training and inference run offline after setup.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -e ".[comic]"
& $py -m services.comic.sources
& $py -m services.comic.sources --model
& $py -m services.comic.plays
& $py -m services.comic.data --mine
& $py -m services.comic.data
& $py -m services.comic.features
& $py -m services.comic.train trial3
& $py -m services.comic.export trial3
& $py -m services.comic.setup
& $py -m services.comic.evaluate trial3
```

Inspect `.artifacts/comic/adapters/trial3/comparison.json`, particularly support, stop requests, unsupported actions, repetition and wrong calculations. Use `& $py -m services.comic.setup trial3` to make a reviewed build selectable for testing. Restart the desktop app. Only register trusted local builds. Use a fresh run name for each fit. Repeat feature extraction after edits to prompts, targets or split assignments. A changed corpus hash invalidates the feature cache.

To create a reduced-strength export from an existing trial, run `& $py -m services.comic.export trial3light --from-run trial3 --scale 0.35`. Evaluate and register the new name separately. Only the GGUF alpha is scaled. The PEFT files retain full strength. For training with different data, review the new inbox first. The instructor examples in runtime.py should remain outside the evaluation splits.

## Technical choices

* Training uses only the language layers from [Huihui Qwen3.5 2B abliterated](https://huggingface.co/huihui-ai/Huihui-Qwen3.5-2B-abliterated/tree/b2e291a65f29a9b148981fa5299caea5d35bd4c8). The loader verifies the shard hash, strictly matches text weights, uses the model's chat template with thinking disabled, and streams one layer at a time in float32. No separate general-companion fine-tune was performed.
* The frozen model computes final feed-forward inputs and residual outputs once. Only the last down projection changes, so its LoRA delta can be added to those cached outputs before the final normalization and language head. The rank-8 update has 65,536 trainable parameters, alpha 16. This saves CPU work and limits how much conversational behavior can change. Cache size and vocabulary projection cost grow with token count. Use small batches for this CPU pipeline.
* AdamW uses a 0.0015 learning rate, batches of 64 supervised positions, gradient clipping at 1 and a fixed seed. Training uses a reduced vocabulary of training labels and the strongest 32 base predictions per position. Early stopping uses a fixed validation vocabulary and three epochs of patience. Final token-weighted negative log likelihood uses the full vocabulary. Lower is better. The greedy A/B comparison is a separate generation test.
* Deployment uses [the Q4_K_M quantization of that checkpoint family](https://huggingface.co/mradermacher/Huihui-Qwen3.5-2B-abliterated-GGUF) and [llama.cpp b13171](https://github.com/ggml-org/llama.cpp/releases/tag/b13171). The quantization was published separately. Its checksum is pinned, but the source weight revision used by the quantizer was not independently established. Quantization, desktop history, system instructions and sampling can change replies. The PEFT and GGUF adapters are separate files. Nothing is merged into the parent.
* The renderer still resolves tool intents, arguments, confirmations and execution before chat. Personality-specific receipts are provided by renderer/tools.js. LoRA never gets execution authority. A routing miss can still reach free text. Treat a chat answer as unverified unless the tool panel shows the action. Local turns remain excluded from cloud history. Other personalities and external tools retain their existing provider settings.
