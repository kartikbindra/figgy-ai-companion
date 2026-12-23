# Figgy Desktop

Figgy is a standalone Windows Electron companion. Its local server starts with the window. The ceramic character, chat, and microphone controls have a dedicated interface.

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

The app uses **Codex CLI with a ChatGPT sign-in** for Companion, Existentialist, First Principles, and Hopeless Romantic. Dark Comedian, the default, and the Villain use the installed local Ollama model `huihui_ai/qwen3-abliterated`. Figgy connects to a running Ollama service or starts an app-owned instance when needed. Set `FIGGY_CODEX_BIN`, `FIGGY_PYTHON`, `FIGGY_COMIC_MODEL`, or `FIGGY_VILLAIN_MODEL` before launch only when an installation uses a custom path or model. When Dark Comedian is selected, its model starts loading at launch so the first reply is quicker. Set `FIGGY_WARM=0` to turn that off. [Dark Comedian results and training plan](../../docs/DARK_COMEDIAN.md) The Whisper model download is a one-time setup step. Microphone capture requires permission to use the default Windows input.

## Talk and customize

Click **Talk to Figgy** and speak after **Listening** appears. The input meter shows the signal from the default Windows microphone. For a continuous session, select **Hands-free session** in Settings or say “Figgy, use hands free” while listening. Say “Figgy” before a command. For example, “Figgy, switch to First Principles,” “Figgy, wear headphones,” “Figgy, set volume to sixty percent,” or “Figgy, stop.” Use **Voice commands** to see examples. “Figgy, turn off the microphone” ends the session. Click the microphone to start a new one. The speaker uses the system's default output device.

The six selected Kokoro voices synthesize locally. For the Codex personalities, Figgy sends conversation text to the signed-in Codex service. Electron captures the microphone and transcribes each utterance in memory with Whisper Small English, using Windows Speech as a fallback. Desktop chat and preferences live in the **Figgy Desktop** app-data folder.

### Try the local Qwen3.5-2B pilot

With Ollama running, pull the pilot model and launch Figgy from the repository root in PowerShell.

```powershell
ollama pull qwen3.5:2b-q4_K_M
$env:FIGGY_LOCAL_CHAT = '1'
npm start --prefix apps/figgy-desktop
```

The pilot uses the existing personality prompts on Qwen3.5-2B. To return to the usual launch, start Figgy with `FIGGY_LOCAL_CHAT` unset. [Personality data and training pipeline](../../docs/FIGGY_PERSONALITIES.md#qwen35-2b-training-pilot)

## Tools

Say “Figgy” before tool commands in hands-free mode. Push-to-talk also accepts direct timer, reminder, search, screen, and Spotify requests without the name. You can type requests such as “Could you set a timer?” and then answer “For two minutes.” The active personality provides the acknowledgement after Figgy runs the action or when the tool needs your input.

Dark Comedian also understands indirect requests such as “eggs are boiling, shout when seven minutes are up” or “this room needs some Arijit Singh.” The local model suggests a tool, and the desktop checks and runs it. Times always come from your own words. Journal saves, calls, and screenshots still wait for you in their panels.

| Tool | Example | What happens |
| --- | --- | --- |
| Timer | “Set a timer for five minutes” or “Start a Pomodoro” | The timer supports pause, resume, cancel, and status. A Pomodoro alternates 25-minute focus sessions and 5-minute breaks, with a 15-minute break after the fourth focus session. Press **Resume** to start each new phase. |
| Reminders | “Remind me to stretch in 20 minutes” or “List reminders” | Named reminders run alongside the timer while the desktop window is open. You can also give a time of day, as in “Remind me to call home at 6 pm.” Figgy asks for the time if you leave it out. Add “and repeat” for a repeating reminder. Use the listed ID to cancel it or select its **Cancel** button. |
| Web search | “Search the web for meteor showers” or “Fact-check that Venus has no moons” | Figgy shows Brave Search links and snippets. Fact checks use the signed-in Codex service to assess those snippets and cite the numbered results. Set `BRAVE_SEARCH_API_KEY` in the launch environment. [Brave API setup](https://api-dashboard.search.brave.com/documentation/guides/authentication) |
| Journal and Mindset Vault | “Save progress to my journal. Finished my practice set.” or “Save a thought to my Mindset Vault. Small breaks helped me focus.” | Progress goes into today's journal using the computer's date. Thoughts go into the Mindset Vault. |
| Screen description | “What’s on my screen?” | Choose a display and review one screenshot. Select **Describe screenshot** to send that image to the signed-in Codex service. |
| Spotify | “Play something romantic” or “Pause music” | Song and mood requests show matching Spotify search links. Play, pause, next, and previous control an active Spotify desktop session on Windows. Start a track in the Spotify desktop app before using playback controls. |
| Phone | “Call Alex” or “Call +1 202 555 0100” | Review a number, then select **Dial** to open the system calling app. On Windows this requires a calling app registered for `tel:` links. |

### Connect the journal and Mindset Vault

Launch Figgy from PowerShell with your journal endpoint and its write token.

```powershell
$env:FIGGY_JOURNAL_URL = 'https://your-journal.example.com/mcp'
$env:FIGGY_JOURNAL_TOKEN = Read-Host 'Journal write token' -MaskInput
npm start --prefix apps/figgy-desktop
```

For double-click launches, set `url` and `token` in `.neuron-dj/journal.json` at the repository root. Set `server_name` in the same file or `FIGGY_JOURNAL_SERVER` in the environment to check the server's reported name. The file is local and ignored by Git. A locally running server can use a loopback URL like `http://127.0.0.1:3000/mcp`.

To filter a private service name from chat and speech, set `label` in `.neuron-dj/private-labels.json`. Figgy uses “journal” in its place.

Type **Check journal connection** to verify that the configured token can access both save tools. Begin spoken commands with **Figgy**.

### Figgy Phone

The optional handheld listener adds a control panel to Figgy Phone. It shows the connection, conversation phase, active personality, and separate desktop and handheld timers. **Stop reply** targets the reply shown on the phone. The original dialer remains available on the same page.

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

Enter a number or type **Call Alex** and then enter the number. To enable **Choose contact** in supported Android browsers, serve the page over HTTPS with `--cert` and `--key` using a certificate trusted by the phone. You can also host `phone.html`, `phone-page.js`, `phone.js`, `timer.js`, and `styles.css` together on an HTTPS static host. Dialing and contact selection run in the phone’s browser.

## Developer preview and tests

From the repository root, serve the renderer directly for browser testing:

```powershell
.\.venv\Scripts\python.exe -m scripts.figgy_desktop --port 8798
```

Open `http://127.0.0.1:8798/`. The preview stores its own state in `.neuron-dj/figgy-desktop`. From the repository root, run `npm ci` to install the shared test dependencies, then run `npm test --prefix apps/figgy-desktop` for desktop commands and tool flows. Run `python -m pytest tests/test_figgy_desktop.py` for the server.
