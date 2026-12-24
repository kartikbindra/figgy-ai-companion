# Figgy handheld firmware

**Using a standard ESP32 (ESP32-D0WD)?** Follow [HANDHELD.md](HANDHELD.md) for the parts, wiring and Arduino sketch. The rest of this page covers the ESP32-S3 build.

The ESP32-S3 uses ESP-IDF 5.5 and FreeRTOS. The handheld runs its Pomodoro, LED feedback, and button handling independently of Windows. When connected, it records short button-triggered clips and sends 16 kHz mono PCM to the Figgy Desktop listener. The open desktop window routes the recording through its existing speech recognition and conversation flow. Kokoro generates the reply on the PC and the handheld plays the 24 kHz WAV through I2S.

## Button and LED behavior

| Action | Result |
| --- | --- |
| Tap when idle | Start a recording when the PC is available. Tap again to send it early or let the capture limit end it. |
| Press during a reply | Stop local speaker playback and send a stop request for that reply when connected. |
| Hold for about a second and release | Start, pause, or resume the handheld Pomodoro. |
| Hold for at least 3.5 seconds and release | Cancel the handheld Pomodoro. |

Green means recording, purple means processing, and blue means playback. Red indicates an offline link, with a blinking amber transition during reconnect. A white pulse confirms a button press. At the end of a Pomodoro phase, the device rings and waits for a hold to start the next phase. The handheld timer continues if the network drops and appears in Figgy Phone after reconnecting. A board reboot clears the timer.

## Build and configure

Run these commands from `firmware` in an ESP-IDF 5.5 terminal.

```sh
idf.py set-target esp32s3
idf.py menuconfig
idf.py build
```

In **Figgy handheld**, enter the Wi‑Fi network, the listener base URL, and the matching device key. Use the Windows computer’s LAN IP in the URL. The firmware supports separate Philips I2S microphone and amplifier connections, a button wired for active-low input, and three PWM RGB channels. Enter the actual GPIO numbers and microphone slot once the wiring is known. GPIOs default to disabled. An enabled, configured PSRAM allows a recording of up to six seconds, with a three-second fallback when a smaller buffer fits in internal RAM.

Use plain HTTP only on a trusted LAN. For an HTTPS device URL, configure a reachable time server to validate the certificate. The device uses the ESP-IDF certificate bundle by default. For a private certificate authority, place its PEM certificate in `firmware/ca.pem` before building. The device also checks the URL host against the certificate.

The first pass supports one paired handheld. The microphone uses push-to-talk, and reachability is through the configured HTTP or HTTPS endpoint. See [Figgy Desktop setup](../apps/figgy-desktop/README.md#figgy-phone) for enabling the listener.

### ESP32-S3-WROOM-1-N16R8 breadboard prototype

[The board profile](sdkconfig.figgy-n16r8) configures 16 MB flash, octal PSRAM, and the pins below. In the ESP-IDF 5.5 PowerShell, run this from `firmware` with a fresh `sdkconfig`. If one already exists, use `menuconfig` to apply the profile values to the saved configuration.

```powershell
$env:SDKCONFIG_DEFAULTS = 'sdkconfig.figgy-n16r8'
idf.py menuconfig
idf.py -p COM5 flash monitor
```

Set the Wi-Fi credentials, listener URL, and device pairing key under **Figgy handheld** before flashing. Replace `COM5` with the board's port. `Ctrl+]` exits the serial monitor. Keep the generated `sdkconfig` and firmware binaries private because they contain the Wi-Fi credentials and key.

| Part | Connections |
| --- | --- |
| Momentary button | `GPIO4` to `GND` through the switch. Firmware enables the internal pull-up. |
| Common-cathode RGB LED | `GPIO5` red, `GPIO6` green, `GPIO7` blue, each through its own 220 Ω resistor. Connect the common leg to `GND`. |
| INMP441 I²S mic | `SCK` to `GPIO8`, `WS` to `GPIO9`, `SD` to `GPIO10`, `VDD` to `3V3`, and `L/R` and `GND` to `GND`. Fit a 100 kΩ pull-down from `SD` to `GND` if the breakout lacks one. |
| MAX98357A I²S amp | `BCLK` to `GPIO11`, `LRC` to `GPIO12`, `DIN` to `GPIO13`, `VIN` to the board's USB-derived `5V`, and `GND` to `GND`. Leave `GAIN` and `SD` at the breakout's defaults. Grounding `SD` shuts down the amp. |
| 8 Ω speaker rated 2 W or more | Connect its two leads across `SPK+` and `SPK-` on the amp. Both outputs drive the speaker and must stay isolated from ground. |

## Tests without a board

Run from the repository root. In a Visual Studio Developer PowerShell, the native tests compile the same button, timer, reconnect, LED, and WAV-format code used in firmware.

```powershell
New-Item -ItemType Directory -Force .artifacts/handheld-tests
cl.exe /nologo /W4 /WX /std:c11 /I firmware/main /Fo.artifacts/handheld-tests/ /Fe.artifacts/handheld-tests/state-test.exe firmware/main/state.c firmware/main/audio_format.c firmware/tests/state_test.c
.\.artifacts\handheld-tests\state-test.exe
.\.venv\Scripts\python.exe -m pytest tests/test_figgy_desktop.py tests/test_figgy_link.py -q
npm test --prefix apps/figgy-desktop
```

The software tests exercise recording and speech routing with substitute providers and start the two HTTP listeners on loopback. Physical bring-up should check the LED wiring, button behavior, microphone slot and levels, speaker output, and recovery after disconnecting Wi‑Fi mid-Pomodoro.
