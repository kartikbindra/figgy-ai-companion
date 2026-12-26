# Figgy's mean mode

This folder is the only personality Figgy has. The desktop app, handheld, terminal and web chat all use it.

## Use it

1. Install [Ollama](https://ollama.com) and get the trained model (5 GB):

   ```sh
   ollama pull bhattacharyadevyansh/figgy-mean
   ollama cp bhattacharyadevyansh/figgy-mean figgy-mean
   ```

   The second line matters, because Figgy looks for the name `figgy-mean`.

2. Start Figgy as usual, or talk to it in the terminal from the project folder (on Windows, use `.venv\Scripts\python.exe`):

   ```sh
   .venv/bin/python scripts/figgy_cli.py --silent
   ```

If `figgy-mean` is not installed, Figgy uses the base model, `huihui_ai/qwen3-abliterated`, with the same prompt. The model is not in git because it is 5 GB. You can also train it yourself, as described below.

| Setting | What it does |
| --- | --- |
| `FIGGY_USER` | The name Figgy calls the user. The default is Kartik. |
| `FIGGY_MODEL` | Use this Ollama model instead of the automatic choice. |
| `FIGGY_CONTEXT_TOKENS` | How much of the chat the model reads. The default is 6144. |

## Change it

| File | What is in it |
| --- | --- |
| `prompt.py` | How Figgy talks. **Start here to change the voice.** |
| `chat.py` | Builds the prompt, asks the model, and retries a reply that repeats itself |
| `tools.py` | The tools (timer, music, notes) and the check for whether the user wants one |
| `sums.py` | Works out sums in code, because the model gets them wrong |
| `training/` | The training pairs and the scripts that made `figgy-mean` |

To use it from other code:

```python
import threading
from services.inference.work import GenerationOptions
from services.mean import chat

runtime = chat.runtime()
runtime.check_model()
message = 'I skipped the gym again.'
print(chat.crisis_reply(message) or chat.answer(
    runtime, message, [], (), threading.Event(), lambda text: None,
    tools=False, options=GenerationOptions(chat.TEMPERATURE))[0])
```

**Always call `crisis_reply` first.** When someone writes about suicide or self-harm, it returns a serious reply with helpline numbers, and the model must not answer. The rules live in `services/personality/crisis.py`. Keep that check in anything you build on this.

## Train it

Needs an Apple Silicon Mac with 16 GB, about 50 GB of free disk, and nothing else heavy running.

```sh
.venv/bin/python -m pip install -e ".[train]"
brew install llama.cpp

# The full weights (16 GB) and a 4-bit copy to train on
.venv/bin/hf download huihui-ai/Huihui-Qwen3-8B-abliterated-v2 --local-dir .artifacts/mean/models/base
.venv/bin/python -m mlx_lm convert --hf-path .artifacts/mean/models/base --mlx-path .artifacts/mean/models/mlx-4bit -q

# Step 1: prefer the crueller, sharper reply (about 3.5 hours)
.venv/bin/python -m services.mean.training.train voice

# Step 2: stop it answering ordinary messages with a tool (about 1 hour)
.venv/bin/python -m services.mean.training.train final --start .artifacts/mean/adapters/voice/epoch-2 \
  --pairs services/mean/training/repair.json --tools 16 --epochs 2

# Step 3: load it into Ollama (about 2 minutes)
.venv/bin/python -m services.mean.training.export .artifacts/mean/adapters/final/epoch-1 figgy-mean
```

`pairs.json` holds 136 pairs of a better and a worse reply to the same message. `repair.json` holds 52 messages the model wrongly answered with a tool. To share a newly trained model, run `ollama cp figgy-mean NAME/figgy-mean` and `ollama push NAME/figgy-mean` with your own Ollama username. To push the voice further, add pairs to `pairs.json` and run the steps again. Each new message needs its own `id`.

## What was measured

On 26 December 2026, on messages the model had not trained on:

| | Base model, mean prompt | `figgy-mean` |
| --- | --- | --- |
| Ordinary messages wrongly answered with a tool, out of 60 | 0 | 0 |
| Tool requests, chat and facts handled correctly, out of 38 | 37 | 37 |

- **Nobody has compared the two blind yet**, so it is not proven that training made the replies meaner than the prompt alone.
- `figgy-mean` starts too many replies with "You're not": 19 of 40, against 4 of 40 without training.
- Some replies are generic or do not quite make sense, and it can add a wrong claim after a correct answer.
