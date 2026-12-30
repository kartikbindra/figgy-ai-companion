# Figgy Desktop

Figgy is a standalone Electron companion for Windows, and for a Mac with an Apple chip. Its local server starts with the window. The window shows him in 3D, in the shape of the hardware body, above one box where you talk or type.

## Launch

Use Node.js 22.12 or later and the Figgy project virtual environment. From this directory:

```powershell
npm ci
npm exec -- install-electron
npm start
```

After installing once, double-click **Start-Figgy.cmd** to launch. If the Python environment needs setup, from the repository root run:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[voice,desktop]'
.\.venv\Scripts\python.exe -m services.providers.whisper_speech
```

Figgy has one personality, the **Dark Comedian**. It uses the local Ollama model `bhattacharyadevyansh/figgy-mean`, which you install once with `ollama pull bhattacharyadevyansh/figgy-mean` (5 GB). To use the earlier roast voice, close Figgy and double-click **Start-Figgy-Roast.cmd**, which runs `huihui_ai/qwen3-abliterated`. Figgy connects to a running Ollama service or starts an app-owned instance when needed. Set `FIGGY_CODEX_BIN`, `FIGGY_PYTHON`, or `FIGGY_COMIC_MODEL` before launch only when an installation uses a custom path or model. Ollama puts as much of the model in video memory as fits. `FIGGY_DEVICE=cpu` keeps it in system memory, `gpu` asks for every layer, and `auto` is the default. A model that fails to load on the GPU falls back to the CPU. The model starts loading at launch so the first reply is quicker, stays loaded for 30 idle minutes, and is unloaded when Figgy closes. Set `FIGGY_WARM=0` to turn that off. [Dark Comedian results and training plan](../../docs/DARK_COMEDIAN.md) The Whisper model download is a one-time setup step. Microphone capture requires permission to use the default Windows input.

### On a Mac

It needs an Apple chip (M1 or later) and macOS 14 or later. The commands are the same with `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`, and **Start-Figgy.command** starts him. What differs:

- **Permissions:** he starts from Terminal, so macOS asks whether *Terminal* may use the microphone, your folders and Spotify. Seeing the screen has to be allowed in System Settings, under Privacy & Security, and counts from the next start.
- **Files:** he changes files only in your home folder and on other disks, never in `Library`, `Applications` or a hidden folder. Deleted files go to the Trash.
- **Speech:** Whisper is the only speech recognition. There is no second one as on Windows.

Nobody on this project has a Mac. The [Mac workflow](../../.github/workflows/mac.yml) follows the setup and opens the window on one of GitHub's, without a language model, a microphone or a handheld. `node apps/figgy-desktop/tests/real-window.mjs` is its check of the real window, and also runs on Windows.

### Your own settings

Copy `.env.example` at the repository root to `.env`, fill in what you use, and restart Figgy. It holds the name Figgy calls you (`FIGGY_OWNER`), your pronouns (`FIGGY_PRONOUNS`: he, she or they) and your keys, such as `BRAVE_SEARCH_API_KEY`. Any other variable on this page works there too. A variable that is already set in the environment wins over the file. Git ignores `.env`, but a backup or sync service such as OneDrive still copies it with the folder.

To hand Figgy to someone else, give them a fresh copy of the repository without `.env`, `.figgy` and `.neuron-dj`. Chats, memories, to-dos and the built-in journal are kept separately, in the **Figgy Desktop** app-data folder of your account (`%APPDATA%` on Windows, `~/Library/Application Support` on a Mac).

## Talk and customize

Press **Talk**, or click Figgy himself, and speak after **Listening** appears. The bars on his screen follow your voice. The same button becomes **Send** when you type and **Stop** while he thinks or speaks. Figgy uses the default Windows microphone and speaker.

Everything else is one click away at the top of the window. A panel opens next to him, so you can keep talking and see what a setting does. Escape closes it.

- **Chat** has what you both said, and **New chat**.
- **Journal** is [the built-in journal](#the-built-in-journal). It is not there when you connected your own.
- **What he can do** lists things to say. Press a line to put it in the box.
- **Settings** has his voice, the microphone, what he wears (sprout, top hat, beanie), light or dark, and memory.
- **Pet mode** makes him [small](#pet-mode).

A running timer and your reminders stand above the box, each with a cross to cancel it.

For a continuous session, choose **Hands-free** in Settings or say “Figgy, use hands free” while listening. Say “Figgy” before a command, like “Figgy, put on the beanie,” “Figgy, set volume to sixty percent,” or “Figgy, stop.” “Figgy, turn off the microphone” ends the session.

Figgy speaks in one of two Kokoro blends, **Puck + Fable** (the default) or **Puck + Michael**. Choose under **Voice** in Settings. On this computer he starts a longer sentence before all of it is made; a handheld gets each sentence whole. A new voice or Kokoro model needs `python -m scripts.learn_voice_levels` first.

The Kokoro voice synthesizes locally, and chat stays on this computer. Fact checks and screen descriptions use **Codex CLI with a ChatGPT sign-in**. Electron captures the microphone and transcribes each utterance in memory with Whisper Small English, using Windows Speech as a fallback. Desktop chat and preferences live in the **Figgy Desktop** app-data folder.

## Pet mode

Select **Pet mode** at the top of the window, or say “Figgy, pet mode”. The window hides and a small 3D Figgy, in the shape of the hardware body, stays on top of your other windows.

- **Click him** to talk. Click again to send, or to cut him off while he thinks or speaks.
- **Drag him** anywhere, on any screen. He remembers the place.
- **Point at him** for four buttons: talk, type, stop (while he is busy) and open the window.
- **Right-click him** for his size (small, medium, large), what he wears (sprout, top hat, beanie), **Speak replies**, **Open Figgy** and **Quit Figgy**. He wears the same hat in the window.

His face and body show what he is doing: listening, thinking, speaking, just finished, cut off, being carried, or asleep after two minutes without anything to do. Replies appear in a bubble next to him, and questions from a job have **Yes** and **No** there. Clicks beside him go to the window underneath, and he takes the keyboard only while you type to him. Timers, reminders and hands-free sessions keep running. Anything that needs a panel opens the window again.

The 3D model, for the window and the pet, is `renderer/figgy-cube.bin`. After changing the print files, build it again with `python -m scripts.build_pet_model` from the repository root.

## Tools

Say “Figgy” before tool commands in hands-free mode. Push-to-talk also accepts direct timer, reminder, search, screen, and Spotify requests without the name. You can type requests such as “Could you set a timer?” and then answer “For two minutes.” The active personality provides the acknowledgement after Figgy runs the action or when the tool needs your input.

Dark Comedian also understands indirect requests such as “eggs are boiling, shout when seven minutes are up” or “this room needs some Arijit Singh.” The local model suggests a tool, and the desktop checks and runs it. Times always come from your own words. Journal saves, calls, and screenshots still wait for you in their panels.

| Tool | Example | What happens |
| --- | --- | --- |
| Timer | “Set a timer for five minutes” or “Start a Pomodoro” | The timer supports pause, resume, cancel, and status. A Pomodoro alternates 25-minute focus sessions and 5-minute breaks, with a 15-minute break after the fourth focus session. Press **Resume** to start each new phase. |
| Reminders | “Remind me to stretch in 20 minutes” or “List reminders” | Named reminders run alongside the timer while the desktop window is open. You can also give a time of day, as in “Remind me to call home at 6 pm.” Figgy asks for the time if you leave it out. Add “and repeat” for a repeating reminder. Use the listed ID to cancel it, or press its cross. |
| To-do list | “Add a task to buy milk, due tomorrow” or “Which of my tasks are overdue?” | Figgy adds, lists, changes and ticks off to-dos. He asks before deleting one. |
| Files | “Where is my resume?” or “Add up my invoices and save the total” | See [Jobs](#jobs). |
| Web search | “Search the web for meteor showers” or “Fact-check that Venus has no moons” | Figgy shows Brave Search links and snippets. Fact checks use the signed-in Codex service to assess those snippets and cite the numbered results. Set `BRAVE_SEARCH_API_KEY` in [your settings](#your-own-settings). [Brave API setup](https://api-dashboard.search.brave.com/documentation/guides/authentication) |
| Journal and Mindset Vault | “Save progress to my journal. Finished my practice set.” or “Save a thought to my Mindset Vault. Small breaks helped me focus.” | Progress goes into today's journal using the computer's date. Thoughts go into the Mindset Vault. For reading, tags, lists and books, see [the built-in journal](#the-built-in-journal). There, a thought becomes a journal entry. |
| Screen description | “What’s on my screen?” | Choose a display and review one screenshot. Select **Describe screenshot** to send that image to the signed-in Codex service. |
| Spotify | “Play something romantic” or “Pause music” | Song and mood requests show matching Spotify search links. Play, pause, next, and previous control an active Spotify desktop session. Start a track in the Spotify desktop app before using playback controls. |
| Phone | “Call Alex” or “Call +1 202 555 0100” | Review a number, then select **Dial** to open the system calling app. On Windows this requires a calling app registered for `tel:` links. |

### Jobs

A request about your to-dos or files becomes a job. The local model works in steps, up to 10 steps and about 90 seconds, and each step is listed under the reply. **Stop** ends the job, and Figgy says what was already done. You hear the plain result first, then one insult.

- **Where he can look:** the whole computer. A search by name starts with Desktop, Documents, Downloads, Pictures, Music and Videos, then the rest of your folders and every drive. It stops after 8 seconds and says so. It skips hidden folders, app data and files that exist only in OneDrive.
- **What he can read:** text and Word files, up to 2 MB. Not PDF or Excel yet.
- **What he asks about first:** replacing, moving, renaming or deleting. Answer yes or no within five minutes, by button, text or push-to-talk. In a hands-free session, start the answer with “Figgy.” Anything else you say drops the job. Deleted files go to the Recycle Bin.
- **What he never changes:** system files, installed programs, the main folders themselves, and Figgy's own private files.
- **What he will not do because a file says so:** a change runs only when your own words ask for that kind of change.
- **What he cannot do yet:** email, calendar, printing, opening apps, or moving things between drives.

The report is built from what the tools really did, not from what the model says. The code is in `services/agent`, and `python -m scripts.pilot_agent` tests it on made-up files.

### The built-in journal

Figgy has a journal of his own. It needs no account and no setup, and it stays on this computer, next to your chats in the **Figgy Desktop** app-data folder. Open it with the **Journal** button or "Figgy, open my journal".

- **By voice or text:** "Write in my journal: went for a run, tag it Sport 4", "What did I write last week?", "Add milk to my shopping list", "I finished Dune, mark it as read". A tag that does not exist yet is made when you name it.
- **In the window:** write for any day, search, tick off lists, delete, and save a copy as a text file in Documents. Figgy himself never deletes or rewrites an entry.
- **Thoughts** are saved as entries. There is no Mindset Vault here, and your tasks are Figgy's own to-do list.

The built-in journal is off as soon as `.env` has one of the settings below. Figgy never copies entries between the two.

### Connect your own journal and Mindset Vault

With these settings, Figgy uses that journal's own tools. When the journal is on this computer, he starts it when he opens and stops it when he closes. It is a small Node program that runs on the processor, with no window and no video memory. It reads its database keys from its own `.env.local`, and Figgy never sees them.

Set these in [your settings](#your-own-settings):

| Setting | What it is |
| --- | --- |
| `FIGGY_JOURNAL_URL` | The address, ending in `/mcp`. On this computer, any free port, like `http://127.0.0.1:47319/mcp` |
| `FIGGY_JOURNAL_TOKEN` | Any random text of 32 characters or more. Only programs that know it can use the journal |
| `FIGGY_JOURNAL_SERVER` | The name in the journal's `package.json`. Figgy checks it before he sends anything |
| `FIGGY_JOURNAL_FOLDER` | The journal's folder on this computer. Leave it out for a journal that runs somewhere else over `https` |

The folder needs [Node.js](https://nodejs.org) 20 or later, `npm ci`, and its own `.env.local`. If the journal does not start, the reason is in `.figgy/journal.log`.

What you can ask, in your own words:

- **Entries:** “What did I write in my journal last week?” or “Add to my journal for yesterday: fixed the amplifier noise, tag it Acads 4.” The day, the tag and the score only come from your words.
- **Numbers:** “How many days did I miss in my journal this month?”
- **Tags:** “What tags do I have in my journal?” or “Make a new journal tag called Music.”
- **Lists:** “Add milk and eggs to my shopping list,” “I bought the eggs, tick them off my shopping list,” or “Which books do I still have to read?” The journal's task list is separate from Figgy's to-do list. Say “journal tasks” for that one.
- **Mindset Vault:** “Save a thought in my Mindset Vault: small breaks help.” The vault is add-only. Neither Figgy nor the journal's tools can read it, not even how much is in it. Open it on the journal's own website.

A plain note, like “Save progress to my journal. Finished my practice set,” still saves the exact text. The journal has no tool to delete or edit, so Figgy cannot either. When he would write words that you did not say, he shows them and waits for a yes. If a save is not confirmed, he says so and does not try again.

To filter a private service name from chat and speech, set `label` in `.figgy/private-labels.json`. Figgy uses “journal” in its place.

Type **Check journal connection** to verify that Figgy can reach the journal and save to it. Begin spoken commands with **Figgy**.

### Figgy Phone

The optional handheld listener adds a control panel to Figgy Phone. It shows the connection, conversation phase, and separate desktop and handheld timers. **Stop reply** targets the reply shown on the phone. The original dialer remains available on the same page.

To enable the listener, set these variables in the PowerShell session that launches Figgy Desktop. Use distinct random keys of 24 to 128 letters or digits. The phone asks for `FIGGY_PHONE_TOKEN`. Enter `FIGGY_DEVICE_TOKEN` in the ESP32 configuration.

```powershell
$env:FIGGY_LINK_HOST = '0.0.0.0'
$env:FIGGY_PHONE_TOKEN = Read-Host 'Phone pairing key' -MaskInput
$env:FIGGY_DEVICE_TOKEN = Read-Host 'Device pairing key' -MaskInput
npm start --prefix apps/figgy-desktop
```

Open `http://<your-PC-LAN-address>:8799/` from the phone on the same trusted Wi‑Fi network. `FIGGY_LINK_PORT` changes the default port. For HTTPS, set `FIGGY_LINK_CERT` and `FIGGY_LINK_KEY` to the certificate and private-key paths. The phone and handheld must trust the certificate. Leave `FIGGY_LINK_HOST` unset for the regular desktop-only launch. See [firmware setup and tests](../../firmware/README.md).

For the standalone dialer, run this from the repository root and open the same address on the phone. Run either listener on port 8799 at a time.

```powershell
.\.venv\Scripts\python.exe -m scripts.figgy_phone --host 0.0.0.0
```

Enter a number or type **Call Alex** and then enter the number. To enable **Choose contact** in supported Android browsers, serve the page over HTTPS with `--cert` and `--key` using a certificate trusted by the phone. You can also host `phone.html`, `phone-page.js`, `phone.js`, `timer.js`, `styles.css`, and the `figtree` files together on an HTTPS static host. Dialing and contact selection run in the phone’s browser.

## Developer preview and tests

From the repository root, serve the renderer directly for browser testing:

```powershell
.\.venv\Scripts\python.exe -m scripts.figgy_desktop --port 8798
```

Open `http://127.0.0.1:8798/`. The preview stores its own state in `.figgy/figgy-desktop`. From the repository root, run `npm ci` to install the shared test dependencies, then run `npm test --prefix apps/figgy-desktop` for desktop commands and tool flows. Run `python -m pytest tests/test_figgy_desktop.py` for the server.
