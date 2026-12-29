"""The desktop server asks Windows not to slow it down."""
import subprocess
import sys
import unittest

from scripts.figgy_desktop import ask_full_speed

READ_BACK = """
import ctypes
from scripts.figgy_desktop import ask_full_speed
assert ask_full_speed()
state = (ctypes.c_ulong * 3)(1, 0, 0)
kernel = ctypes.WinDLL('kernel32')
kernel.GetCurrentProcess.restype = ctypes.c_void_p
kernel.GetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
assert kernel.GetProcessInformation(kernel.GetCurrentProcess(), 4, state, 12)
print(list(state))
"""


class FullSpeedTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'Windows only')
    def test_windows_keeps_the_setting(self):
        # In a process of its own, so that the test run's own speed is left alone.
        done = subprocess.run([sys.executable, '-c', READ_BACK], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), '[1, 1, 0]', done.stderr)

    @unittest.skipIf(sys.platform == 'win32', 'Other systems only')
    def test_other_systems_are_left_alone(self):
        self.assertFalse(ask_full_speed())


if __name__ == '__main__':
    unittest.main()
