# Figgy

A voice companion that runs on your own computer and is mean about it. He chats, keeps your to-dos, works with your files and keeps a journal, built in or your own. The model runs locally through Ollama.

- **New here?** Open [the welcome page](apps/figgy-welcome/welcome.html) in a browser. It sets Figgy up step by step on Windows or on a Mac with an Apple chip, or writes a prompt so that Claude Code can do it. Its second page, **What he can do**, lists every tool and product. `node scripts/build_welcome.mjs` builds it from `apps/figgy-welcome`.
- **[Figgy Desktop](apps/figgy-desktop/README.md):** setup, voice, tools, jobs and the journal. Start it with `apps/figgy-desktop/Start-Figgy.cmd`.
- **Your settings:** copy `.env.example` to `.env`. It holds your name, your keys and, if you use a journal app of your own, where that is.
- **Your private files:** `.figgy` in this folder and the **Figgy Desktop** app-data folder. Git ignores both.
- **[Dark Comedian](docs/DARK_COMEDIAN.md)**, **[voice speed](docs/LATENCY_PLAN.md)** and **[the plan for jobs](docs/PRODUCTIVITY_PLAN.md)** explain how he works.
- **The handheld:** `hardware` has the body and `firmware` has the program for the ESP32.

**Figgy CLI**

Run the standalone Companion CLI from the project folder in PowerShell. It opens with Dark Comedian on the local `huihui_ai/qwen3-abliterated` checkpoint, so start `ollama serve` if needed. [Dark Comedian results and training plan](docs/DARK_COMEDIAN.md)

Companion and the other personalities use GPT-6 Luna through your existing ChatGPT sign-in and the Codex CLI. They need no Figgy server or API key. If needed, run `codex login` first and choose **Sign in with ChatGPT**.

```powershell
.\.venv\Scripts\python.exe scripts/figgy_cli.py
```

- `/help` lists commands. Try `/personas`, `/persona companion`, `/blend dark_comedian=2 existentialist=1`, and `/new Weekend ideas`. [Character guide](docs/FIGGY_PERSONALITIES.md)
- `/persona homelander` switches to the installed `huihui_ai/qwen3-abliterated` checkpoint through local Ollama. It uses CPU settings because the laptop's GPU runner crashed with this checkpoint. Start `ollama serve` if needed and use `/check` to verify the local connection. Mixed blends use Luna. Local Villain exchanges and memories sourced from them stay out of later Luna prompts.
- `/preview` plays a sample. `/voices kokoro`, `/voices system`, and `/voices edge en-GB` list choices. Use `/voice kokoro auto` to follow the personality, `/voice edge en-GB-RyanNeural` for Ryan, or `/voice system Microsoft Hazel Desktop` for an installed Windows voice. Edge sends spoken text to Microsoft. [Kokoro setup](docs/VOICE_LATENCY.md)
- `/autospeak stream` plays complete phrases as the model replies. `/autospeak full` reads the finished reply, `/autospeak off` disables automatic speech, and `/read` replays a reply. Playback turns em dashes into audible punctuation pauses. Ctrl+C stops the active operation.
- `/languages` lists installed Windows dictation languages. `/mic` captures one utterance as a draft. Use `/draft <edited text>` to edit it and `/send` to submit it.

The CLI stores its chats, memories, and preferences in `.figgy/figgy-cli.sqlite3`. Luna replies use Codex plan limits. `/variation` and `/tokens` are prompt guidance for Luna and generation settings for local Qwen. [Codex App Server](https://learn.chatgpt.com/docs/app-server)

**Figgy Style Picker**

Open [the picker](apps/figgy-style-picker/index.html) in a browser to rate three replies for each of 512 prompts. You can rate for all personas or a single persona, choose a different reply on the follow-up, and write your own version. The browser saves your place and ratings.

Use **Make a Figgy prompt** to copy a short draft into the web app's speaking preferences or the CLI's `/preferences` command. The full draft includes chosen examples you can paste into a new Figgy chat. **Download all ratings** saves the preferences and simulated tool cases as JSONL for later review.

**The old studio**

The Neuron DJ web studio is still in this repository, but Figgy does not use it. See [docs/STUDIO.md](docs/STUDIO.md).
