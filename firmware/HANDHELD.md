# Figgy handheld on a standard ESP32

The handheld records your voice, streams it to Figgy Desktop over the USB cable, and plays the spoken reply. A small color screen shows Figgy's face. Speech recognition, the personality model and the voice all run on the PC.

The sketch is [figgy_handheld.ino](arduino/figgy_handheld/figgy_handheld.ino). It targets a classic ESP32 (ESP32-D0WD, WROOM-32) and needs no extra Arduino libraries.

## Parts

| Part | Use | Notes |
| --- | --- | --- |
| ESP32 DevKit, 30 or 38 pins | Controller | With a USB **data** cable |
| INMP441 I2S microphone board | Voice input | Must be the I2S type. An analog mic such as MAX9814 or KY-038 will not work |
| MAX98357A I2S amplifier board | Drives the speaker | The ESP32 cannot drive a speaker directly. A PAM8403 is analog and will not work |
| Speaker, 4 or 8 ohm, 2 to 3 W | Voice output | 8 ohm draws less from USB |
| 1.8 inch TFT, 128x160, SPI, ST7735 | Display | The red board with 8 pins: VCC, GND, CS, RESET, A0, SDA, SCK, LED |
| On/off switch or push button | Talk and stop | Set `ON_OFF_SWITCH` in the sketch to match |
| Breadboards and about 25 jumper wires | | |
| 470 uF capacitor, 10 V or more | Recommended | Across the amp's VIN and GND. Prevents resets on loud replies. Stripe side to GND |
| 3 single LEDs and 3 x 220 ohm resistors | Optional | Any color. 330 ohm to 1 kohm also works. The display shows the same states |

Solder the header pins on the mic, amp and display. Pins that are only pushed in cause random failures.

## Wiring

Unplug USB first. Every GND joins the same ground rail. These pins match the [animated wiring guide](wiring-guide.html), which shows the wiring step by step. It does not draw the capacitor, and it shows an I2C OLED and one RGB LED where this build uses the SPI screen and three single LEDs. For those two parts, follow the table.

| Part | Pin | ESP32 |
| --- | --- | --- |
| **Mic INMP441** | VDD | **3V3** (5 V destroys it) |
| | GND | GND |
| | L/R | GND |
| | SCK | GPIO 32 |
| | WS | GPIO 33 |
| | SD | GPIO 35 |
| **Amp MAX98357A** | VIN | **5V / VIN** |
| | GND | GND |
| | LRC | GPIO 25 |
| | BCLK | GPIO 26 |
| | DIN | GPIO 27 |
| | GAIN, SD | leave empty |
| **Speaker** | two wires | amp SPK+ and SPK-, never to GND |
| **Screen** | VCC and LED | 3V3 |
| | GND | GND |
| | CS | GPIO 5 |
| | RESET | GPIO 16 (RX2) |
| | A0 | GPIO 17 (TX2) |
| | SDA | GPIO 23 |
| | SCK | GPIO 22 |
| | SD_CS, SD_MOSI, SD_MISO, SD_SCK | leave empty |
| **Switch or button** | one side | GPIO 4 |
| | other side (the diagonal leg on a 4-leg button) | GND |
| **3 LEDs** (optional) | long legs, each through its own 220 ohm | GPIO 21 (listen), 19 (think), 18 (speak) |
| | short legs | GND |

The screen cannot report back, so the board cannot tell whether it is connected. `test` shows red, green and blue bars on it.

## Run it

The board talks to the PC through its USB cable. It must stay plugged into the PC, and no Wi-Fi is needed.

1. In Arduino IDE open `arduino/figgy_handheld/figgy_handheld.ino`, choose **ESP32 Dev Module** and the board's port, then upload. If it waits at "Connecting...", hold BOOT. If it stops partway, set **Tools > Upload Speed** to 115200.
2. The board beeps for 3 seconds at every start, which shows that the speaker works.
3. Close the Arduino Serial Monitor. Start Figgy from the repository root and keep it open:

   ```powershell
   .\.venv\Scripts\python.exe -m scripts.figgy_handheld
   ```

   On a Mac it is `.venv/bin/python -m scripts.figgy_handheld`. If the Mac asks whether the accessory may connect, allow it. This has not been tried with a real board yet.

4. The launcher prints the board's log. Type `test` there to check every part, and fix anything that fails.
5. When Figgy looks unimpressed, it is ready. Switch on, speak, and switch off. You can talk for up to 24 seconds.

Figgy starts speaking as soon as its first sentence is ready. After each reply the board's log shows how long that took, counted from the moment you switched off: `First sound 4.70 s after you stopped talking.` Figgy saves the same figure with the turn.

Only one program can use the cable. Close Figgy before uploading a sketch, and close the Serial Monitor before starting Figgy. If the board is not found, add `--serial-port COM11` with its real port. On a Mac, `ls /dev/cu.*` lists the ports.

### Wi-Fi instead of the cable

This lets the board run from any USB charger, but needs a good 2.4 GHz network. On a crowded one the board can stop receiving for seconds or minutes.

1. Set `USB_LINK` to `false` at the top of the sketch.
2. Run the launcher with `--setup-only`. It writes the PC's address and pairing key into `secrets.h`, which Git ignores.
3. Type your Wi-Fi name and password into `secrets.h`, then upload.
4. Start Figgy with `--wifi`. If it says the address changed, upload again. Use the Serial Monitor at 115200 for the log.

Speech goes in small blocks, and any block the PC did not confirm is repeated, over the cable or Wi-Fi.

Figgy always answers as the Dark Comedian. If the model cannot load on the graphics card, it runs on the CPU and replies take about 13 seconds. The window says so, and Figgy moves the model back when it is idle and memory is free.

The first compile of the sketch can take several minutes. Later ones are much faster.

## Faces

The face fills the screen. Type `faces` in the launcher to see all eight, 4.5 seconds each.

| Face | When |
| --- | --- |
| Unimpressed | Ready and waiting |
| Listening | It is recording. The bars follow your voice |
| Thinking | Your words are being sent, or the PC is working on a reply |
| Roasting | It is speaking. The mouth follows its voice, and loud words turn it orange |
| Burn landed | For 4.5 seconds after a reply that played to its end |
| Zipped | For 3 seconds after you stop a reply, and while waiting or speaking at `vol 0` |
| Sleepy | After 2 minutes with nothing to do |
| Lost the PC | Figgy Desktop is not answering |

Words appear only for a problem, a missing PC or a running Pomodoro. The drawings are in [faces.h](arduino/figgy_handheld/faces.h), and [face_test.cpp](tests/face_test.cpp) checks them on a PC, without a board.

## Controls

With `ON_OFF_SWITCH = true` (the default), for an on/off switch or a button you hold down:

| Action | Result |
| --- | --- |
| On | Start talking |
| Off for 0.3 seconds | Send. Shorter breaks are treated as a loose contact and ignored |
| On while Figgy thinks or speaks | Stop the reply and start talking |

With `ON_OFF_SWITCH = false`, for a button that springs back:

| Action | Result |
| --- | --- |
| Tap | Start talking; tap again to send |
| Tap while Figgy thinks or speaks | Stop the reply |
| Hold 1 second, release | Start, pause or resume a Pomodoro |
| Hold 4 seconds, release | Cancel the Pomodoro |

| LEDs | Meaning |
| --- | --- |
| Middle one dim | Ready |
| First one on | Listening |
| Middle one blinking | Thinking |
| Last one flickering | Speaking |
| One light running across | Connecting |
| All three blinking | Not connected to Figgy on the PC |
| First and last blinking | Pomodoro paused |
| All three on | Button is pressed (not used with a switch) |

Commands to type in the launcher: `test`, `talk` (same as a tap, so it works without a button), `stop`, `status`, `vol 60`.

## If something fails

| Symptom | Check |
| --- | --- |
| "Open Figgy on PC" | Figgy is closed, was started with `--wifi`, or the cable only carries power |
| Launcher says the port is in use | Close the Arduino Serial Monitor and any other Figgy window |
| Network not found (Wi-Fi) | The network is 5 GHz only, or the name is misspelled |
| Cannot reach the PC, code -1 (Wi-Fi) | Figgy was started without the launcher, the PC's address changed, the router isolates Wi-Fi clients, or Windows Firewall blocks Python on port 8799 |
| "Looking for PC" (Wi-Fi) | The PC has not answered for 45 seconds. Figgy is closed, or the PC is asleep or off the network. `status` shows missed checks, the longest gap, Wi-Fi drops and rejoins |
| Many rejoins in `status` (Wi-Fi) | The 2.4 GHz channel is crowded, which can stop the board from receiving. It joins again by itself. Set the router's 2.4 GHz channel width to 20 MHz, and move the board away from USB 3 devices |
| Device key rejected | Upload again with the current `secrets.h` |
| "Figgy is busy" | A reply is running, or hands-free is on in the desktop app. Turn hands-free off |
| "Didn't catch that" | No speech was recognized. Speak within about 20 cm, or raise `MIC_GAIN` |
| Board restarts during replies | Power dip. Add the capacitor, lower `vol`, or use a stronger USB supply |
| Screen stays white | Check SCK, SDA, CS, A0 and RESET |
| Screen stays dark | Check VCC, LED and GND |
| Red and blue are swapped | Set `TFT_SWAP_RED_BLUE` to true |
| Colored specks at an edge | Set `TFT_OFFSET_X` or `TFT_OFFSET_Y` to 1 or 2 |
| Picture is upside down | Set `TFT_FLIP` to true |
| "Figgy took too long" | The PC is short of memory for the local model. Close other apps |

Over Wi-Fi the link is plain HTTP, so use it only on a network you trust.
