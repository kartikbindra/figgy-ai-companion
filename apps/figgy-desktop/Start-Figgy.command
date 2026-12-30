#!/bin/sh
# Double-click to start Figgy on a Mac. He starts from Terminal, so macOS asks about Terminal when he needs
# the microphone, your folders or Spotify. Electron by itself does not have all of those questions.
cd "$(dirname "$0")" || exit 1
electron="$PWD/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron"
python="$PWD/../../.venv/bin/python"
if [ ! -x "$electron" ] || [ ! -x "$python" ]; then
  echo "Figgy is not fully installed. Repeat steps 3 and 4 of the setup page."
  exit 1
fi
# In a session of its own, so that closing this Terminal window does not close Figgy.
exec "$python" -c "
import subprocess, sys
quiet = subprocess.DEVNULL
subprocess.Popen(sys.argv[1:], stdin=quiet, stdout=quiet, stderr=quiet, start_new_session=True)
print('Figgy is opening. You can close this window.')" "$electron" "$PWD" "$@"
