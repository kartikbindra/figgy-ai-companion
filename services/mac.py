"""What Figgy asks of macOS, through the scripting tool that comes with every Mac."""
import subprocess


# NSFileManager moves a file to the Trash without the permission that asking Finder would need.
TRASH = """ObjC.import('Foundation');
function run(values) {
  if (!$.NSFileManager.defaultManager.trashItemAtURLResultingItemURLError($.NSURL.fileURLWithPath(values[0]), null, null)) throw new Error('refused');
}"""
# An app that is not installed, or not open, must not be started or asked for.
SPOTIFY = """function run(values) {
  let spotify, open = false;
  try { spotify = Application('com.spotify.client'); open = spotify.running(); } catch (error) {}
  if (!open) return 'no-session';
  spotify[{play: 'play', pause: 'pause', next: 'nextTrack', previous: 'previousTrack'}[values[0]]]();
  return 'ok';
}"""


def script(code, *values, timeout=30):
    """Run a script. The values reach it as plain text, never as code."""
    return subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', code, *values],
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
