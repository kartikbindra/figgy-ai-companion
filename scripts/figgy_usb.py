"""Pass the handheld's requests from its USB cable to Figgy Desktop. Windows only, with no extra packages."""
import ctypes
import http.client
import struct
import threading
import time
import zlib
from collections import deque
from ctypes import wintypes

BAUD = 460800
MAGIC = b'\x00\xf1'
MAX_PAYLOAD = 128 + 4096


def encode(number, status, payload=b''):
    body = struct.pack('<BHH', number, status, len(payload)) + payload
    return MAGIC + body + struct.pack('<I', zlib.crc32(body))


class Splitter:
    """Separate request frames from the log text around them. Damaged frames are skipped."""

    def __init__(self):
        self.data = bytearray()
        self.text = bytearray()

    def feed(self, data):
        """Return complete frames as (number, status, payload)."""
        self.data += data
        frames = []
        while self.data:
            start = self.data.find(MAGIC)
            if start < 0:
                keep = self.data.endswith(MAGIC[:1])  # the second half may still be on its way
                self.text += self.data[:len(self.data) - keep]
                del self.data[:len(self.data) - keep]
                break
            self.text += self.data[:start]
            del self.data[:start]
            if len(self.data) < 7:
                break
            number, status, size = struct.unpack_from('<BHH', self.data, 2)
            if size <= MAX_PAYLOAD and len(self.data) < size + 11:
                break
            body = bytes(self.data[2:7 + size])
            if size <= MAX_PAYLOAD and struct.unpack_from('<I', self.data, 7 + size)[0] == zlib.crc32(body):
                frames.append((number, status, body[5:]))
                del self.data[:size + 11]
            else:
                del self.data[:2]  # look for a real frame inside what seemed to be one
        return frames

    def lines(self):
        *done, rest = bytes(self.text).split(b'\n')
        self.text = bytearray(rest[-500:])
        return [line for raw in done if (line := raw.decode('ascii', 'ignore').strip())]


class Dcb(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('baud', wintypes.DWORD), ('flags', wintypes.DWORD),
                ('words', wintypes.WORD * 3), ('bytes', ctypes.c_byte * 8), ('reserved', wintypes.WORD)]


class SerialPort:
    """A COM port. Opening it does not restart the board."""

    def __init__(self, name):
        api = self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        api.CreateFileW.restype = wintypes.HANDLE
        api.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        for call in (api.ReadFile, api.WriteFile):
            call.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                             ctypes.c_void_p]
        for call in (api.SetCommState, api.SetCommTimeouts):
            call.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        api.SetupComm.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = api.CreateFileW('\\\\.\\' + name, 0xC0000000, 0, None, 3, 0, None)
        if self.handle == wintypes.HANDLE(-1).value:
            self.handle = None
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            settings = Dcb(size=ctypes.sizeof(Dcb))
            self.check(api.BuildCommDCBW(f'baud={BAUD} parity=N data=8 stop=1 dtr=off rts=off', ctypes.byref(settings)))
            self.check(api.SetupComm(self.handle, 16384, 16384))
            self.check(api.SetCommState(self.handle, ctypes.byref(settings)))
            # Reads return as soon as anything arrives, or empty after 20 ms.
            timeouts = (wintypes.DWORD * 5)(0xFFFFFFFF, 0xFFFFFFFF, 20, 0, 2000)
            self.check(api.SetCommTimeouts(self.handle, timeouts))
        except OSError:
            self.close()
            raise

    @staticmethod
    def check(ok):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())

    def read(self):
        buffer, count = ctypes.create_string_buffer(4096), wintypes.DWORD()
        self.check(self.api.ReadFile(self.handle, buffer, 4096, ctypes.byref(count), None))
        return buffer.raw[:count.value]

    def write(self, data):
        count = wintypes.DWORD()
        self.check(self.api.WriteFile(self.handle, data, len(data), ctypes.byref(count), None))
        if count.value != len(data):
            raise OSError('The handheld stopped accepting data.')

    def close(self):
        if self.handle is not None:
            self.api.CloseHandle(self.handle)
            self.handle = None


def usb_ports():
    """List the COM ports of USB devices that are plugged in, leaving out Bluetooth ones."""
    import winreg
    present, found = set(), []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DEVICEMAP\SERIALCOMM') as key:
            for n in range(winreg.QueryInfoKey(key)[1]):
                present.add(winreg.EnumValue(key, n)[1])
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Enum\USB') as root:
            for n in range(winreg.QueryInfoKey(root)[0]):
                with winreg.OpenKey(root, winreg.EnumKey(root, n)) as device:
                    for m in range(winreg.QueryInfoKey(device)[0]):
                        try:
                            with winreg.OpenKey(device, winreg.EnumKey(device, m) + r'\Device Parameters') as key:
                                name = winreg.QueryValueEx(key, 'PortName')[0]
                        except OSError:
                            continue
                        if name in present and name not in found:
                            found.append(name)
    except OSError:
        pass
    return found


class Bridge:
    """Answer the handheld's requests by asking Figgy Desktop's device listener."""

    def __init__(self, host, port, token, *, serial_port=None, log=print, open_port=SerialPort, list_ports=usb_ports):
        self.address, self.token, self.serial_port, self.log = (host, port), token, serial_port, log
        self.open_port, self.list_ports = open_port, list_ports
        self.client = None
        self.commands = deque()
        self.stopping = threading.Event()

    def ask_figgy(self, payload):
        head, _, body = payload.partition(b'\n')
        method, _, path = head.decode('ascii', 'replace').partition(' ')
        if method not in ('GET', 'POST') or not path.startswith('/api/device/'):
            return 400, b''
        headers = {'Authorization': f'Bearer {self.token}'}
        if method == 'POST':
            headers['Content-Type'] = 'application/json' if path.endswith('/heartbeat') else 'audio/x-ima-adpcm'
        for _ in range(2):  # a kept-open connection may have been closed; repeating a request is safe
            if self.client is None:
                self.client = http.client.HTTPConnection(*self.address, timeout=5)
            try:
                self.client.request(method, path, body or None, headers)
                response = self.client.getresponse()
                return response.status, response.read()
            except (OSError, http.client.HTTPException):
                self.client.close()
                self.client = None
        return 503, b''  # Figgy is still opening, or closed

    def talk(self, port, patience=None):
        """Serve one open port. Return if nothing useful arrives within `patience` seconds."""
        splitter, heard, started = Splitter(), False, time.monotonic()
        while not self.stopping.is_set():
            frames = splitter.feed(port.read())
            if len(frames) > 1:
                frames = frames[-1:]  # the board has given up on the older ones and will repeat them
            for number, _status, payload in frames:
                if not heard:
                    self.log('[usb] The handheld is connected.')
                    heard = True
                status, body = self.ask_figgy(payload)
                port.write(encode(number, status, body if len(body) <= 2048 else b''))
            for line in splitter.lines():
                if heard:  # before that it is start-up noise at another speed
                    self.log(line)
            while heard and self.commands:
                port.write(self.commands.popleft().encode('ascii', 'ignore') + b'\n')
            if not heard and patience and time.monotonic() - started > patience:
                return

    def run(self):
        problem = None
        while not self.stopping.is_set():
            names = [self.serial_port] if self.serial_port else self.list_ports()
            now = None if names else 'Plug the handheld into this computer with a USB data cable.'
            for name in names:
                try:
                    port = self.open_port(name)
                except OSError as error:
                    now = (f'{name} is in use. Close the Arduino Serial Monitor.' if isinstance(error, PermissionError)
                           else f'{name} did not open: {error}')
                    continue
                try:
                    self.talk(port, 5 if len(names) > 1 else None)
                    now = 'No handheld answered on ' + ', '.join(names) + '.'
                except OSError:
                    now = 'The handheld was unplugged.'
                finally:
                    port.close()
            if now != problem:
                self.log('[usb] ' + now)
                problem = now
            self.stopping.wait(1)

    def start(self):
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        return thread
