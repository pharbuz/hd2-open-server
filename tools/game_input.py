"""Operate a running game window on Windows: mouse, keyboard and screenshots.

Usage: uv run python tools/game_input.py PID COMMAND...

  at:X,Y          move the pointer to a pixel of a screenshot taken with this tool
  move:DX,DY      move the mouse (in the game: turn)
  click[:S]       press the left button (for S seconds); rclick is the right one
  drag:DX,DY      move the mouse with the left button down (items of the inventory)
  key:NAME[,S]    press a key: esc enter tab space back up down left right a-z 0-9 f1-f10,
                  rctrl (crouch) rshift (crawl)
  hold:NAME,FILE  take a screenshot while a key is held (the scoreboard: S)
  text:WORDS      type lower-case letters, digits and spaces
  shot:FILE       write a PNG of the window
  wait:S          sleep
  second-copy     let another copy of the game start on this computer

The game reads relative mouse movement and scan codes (DirectInput), so tools that set an absolute
pointer position do not work in its menus. Input is only sent while the game window is in front.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import time
import zlib
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

_EXTENDED = 0x100
SCAN_CODES = {"esc": 0x01, "enter": 0x1C, "tab": 0x0F, "space": 0x39, "back": 0x0E, "rshift": 0x36}
SCAN_CODES |= {
    name: _EXTENDED | code
    for name, code in (
        ("up", 0x48),
        ("down", 0x50),
        ("left", 0x4B),
        ("right", 0x4D),
        ("rctrl", 0x1D),
    )
}
for _row, _first in (
    ("1234567890", 2),
    ("qwertyuiop", 0x10),
    ("asdfghjkl", 0x1E),
    ("zxcvbnm", 0x2C),
):
    SCAN_CODES |= {char: _first + i for i, char in enumerate(_row)}
SCAN_CODES |= {f"f{i + 1}": 0x3B + i for i in range(10)}
_CORNER = -4000  # Far enough to reach the top left corner from anywhere.
_INSTANCE_MUTEX = "D54BD597-ACC7-4870-9122-C1D03E7F617D"  # [CONFIRMED: experiment]


def pair(value: str) -> tuple[int, int]:
    """Read ``X,Y``."""
    x, y = value.split(",")
    return int(x), int(y)


def key_and(value: str) -> tuple[int, str]:
    """Read a key name and the optional rest after a comma."""
    name, _, rest = value.partition(",")
    if name not in SCAN_CODES:
        raise ValueError(f"unknown key: {name}")
    return SCAN_CODES[name], rest


def png(width: int, height: int, bgrx: bytes) -> bytes:
    """Encode top-down 32-bit BGRX pixels as a PNG file."""
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgrx[2::4], bgrx[1::4], bgrx[0::4]
    row = width * 3
    lines = b"".join(b"\0" + rgb[y * row : (y + 1) * row] for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        check = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", check)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(lines)) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + body


if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32")
    _gdi32 = ctypes.WinDLL("gdi32")
    _kernel32 = ctypes.WinDLL("kernel32")
    _ntdll = ctypes.WinDLL("ntdll")
    _HANDLE, _INT = wintypes.HANDLE, ctypes.c_int
    for _function, _result, _arguments in (
        (_user32.GetForegroundWindow, _HANDLE, []),
        (_user32.GetDC, _HANDLE, [_HANDLE]),
        (_user32.ReleaseDC, _INT, [_HANDLE, _HANDLE]),
        (_user32.GetWindowThreadProcessId, wintypes.DWORD, [_HANDLE, ctypes.c_void_p]),
        (_user32.GetClientRect, _INT, [_HANDLE, ctypes.c_void_p]),
        (_user32.ClientToScreen, _INT, [_HANDLE, ctypes.c_void_p]),
        (_user32.GetDpiForSystem, wintypes.UINT, []),
        (_user32.IsWindowVisible, _INT, [_HANDLE]),
        (_user32.GetWindowTextLengthW, _INT, [_HANDLE]),
        (_user32.SetForegroundWindow, _INT, [_HANDLE]),
        (_user32.BringWindowToTop, _INT, [_HANDLE]),
        (_gdi32.CreateCompatibleDC, _HANDLE, [_HANDLE]),
        (_gdi32.CreateCompatibleBitmap, _HANDLE, [_HANDLE, _INT, _INT]),
        (_gdi32.SelectObject, _HANDLE, [_HANDLE, _HANDLE]),
        (_gdi32.SetStretchBltMode, _INT, [_HANDLE, _INT]),
        (_gdi32.DeleteObject, _INT, [_HANDLE]),
        (_gdi32.DeleteDC, _INT, [_HANDLE]),
        (
            _gdi32.StretchBlt,
            _INT,
            [_HANDLE, *[_INT] * 4, _HANDLE, *[_INT] * 4, wintypes.DWORD],
        ),
        (
            _gdi32.GetDIBits,
            _INT,
            [_HANDLE, _HANDLE, _INT, _INT, ctypes.c_void_p, ctypes.c_void_p, _INT],
        ),
        (_kernel32.OpenProcess, _HANDLE, [wintypes.DWORD, _INT, wintypes.DWORD]),
        (_kernel32.GetCurrentProcess, _HANDLE, []),
        (_kernel32.CloseHandle, _INT, [_HANDLE]),
        (
            _kernel32.DuplicateHandle,
            _INT,
            [_HANDLE, _HANDLE, _HANDLE, ctypes.c_void_p, wintypes.DWORD, _INT, wintypes.DWORD],
        ),
        (
            _ntdll.NtQueryObject,
            ctypes.c_long,
            [_HANDLE, _INT, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p],
        ),
    ):
        _function.restype = _result
        _function.argtypes = list[Any](_arguments)

    class _Mouse(ctypes.Structure):
        _fields_ = (
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("data", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("extra", ctypes.c_size_t),
        )

    class _Keyboard(ctypes.Structure):
        _fields_ = (
            ("key", wintypes.WORD),
            ("scan", wintypes.WORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("extra", ctypes.c_size_t),
        )

    class _Either(ctypes.Union):
        _fields_ = (("mouse", _Mouse), ("keyboard", _Keyboard))

    class _Input(ctypes.Structure):
        _fields_ = (("kind", wintypes.DWORD), ("value", _Either))

    def _object_text(handle: wintypes.HANDLE, information: int) -> str:
        buffer = ctypes.create_string_buffer(2048)
        if _ntdll.NtQueryObject(handle, information, buffer, 2048, None) < 0:
            return ""
        size, pointer = struct.unpack_from("<H6xQ", buffer)
        return ctypes.string_at(pointer, size).decode("utf-16-le") if pointer else ""

    def release_instance_mutex(pid: int) -> bool:
        """Close the mutex by which a running game stops further copies from starting."""
        same_access, close_source = 2, 1
        process = _kernel32.OpenProcess(0x0040, False, pid)
        me = _kernel32.GetCurrentProcess()
        for number in range(4, 0x4000, 4) if process else ():
            copy = wintypes.HANDLE()
            target = ctypes.byref(copy)
            if not _kernel32.DuplicateHandle(process, number, me, target, 0, False, same_access):
                continue
            # Asking for the name of other kinds of objects can block.
            found = (
                _object_text(copy, 2) == "Mutant"
                and _INSTANCE_MUTEX in _object_text(copy, 1).upper()
            )
            _kernel32.CloseHandle(copy)
            if found:
                options = same_access | close_source
                _kernel32.DuplicateHandle(process, number, me, target, 0, False, options)
                _kernel32.CloseHandle(copy)
                return True
        return False

    class GameWindow:
        """The visible window of one game process."""

        def __init__(self, pid: int) -> None:
            _user32.SetProcessDPIAware()
            self._pid = pid
            found: list[int] = []

            def visit(handle: int, _: int) -> bool:
                if (
                    self._owner(handle) == pid
                    and _user32.IsWindowVisible(handle)
                    and _user32.GetWindowTextLengthW(handle)
                ):
                    found.append(handle)
                return True

            callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            _user32.EnumWindows(callback(visit), 0)
            if not found:
                raise SystemExit(f"process {pid} has no window")
            self._handle = found[0]

        @staticmethod
        def _owner(handle: int) -> int:
            owner = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
            return owner.value

        def activate(self) -> None:
            front = _user32.GetForegroundWindow()
            if self._owner(front) == self._pid:
                return
            # Windows lets only the thread in front hand the foreground over.
            thread = _user32.GetWindowThreadProcessId(front, None)
            me = _kernel32.GetCurrentThreadId()
            _user32.AttachThreadInput(me, thread, True)
            _user32.BringWindowToTop(self._handle)
            _user32.SetForegroundWindow(self._handle)
            _user32.AttachThreadInput(me, thread, False)
            time.sleep(0.4)

        def _send(self, event: _Input, release: bool = False) -> None:
            # A release always goes out: the button or key would stay down in another window.
            if not release and self._owner(_user32.GetForegroundWindow()) != self._pid:
                raise SystemExit("the game window is not in front: stopped")
            _user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_Input))

        def _mouse(self, flags: int, dx: int = 0, dy: int = 0, release: bool = False) -> None:
            self._send(_Input(0, _Either(mouse=_Mouse(dx, dy, 0, flags, 0, 0))), release)

        def _key(self, code: int, up: bool) -> None:
            flags = 0x08 | (0x01 if code & _EXTENDED else 0) | (0x02 if up else 0)
            self._send(_Input(1, _Either(keyboard=_Keyboard(0, code & 0xFF, flags, 0, 0))), up)

        def move(self, dx: int, dy: int, step: int = 8) -> None:
            # Small steps stay below the threshold of the pointer acceleration.
            while dx or dy:
                x, y = max(-step, min(step, dx)), max(-step, min(step, dy))
                self._mouse(0x01, x, y)
                dx, dy = dx - x, dy - y
                time.sleep(0.004)

        def at(self, x: int, y: int) -> None:
            self.move(_CORNER, _CORNER, 40)
            time.sleep(0.1)
            self.move(x, y)

        def click(self, seconds: float, down: int = 0x02) -> None:
            self._mouse(down)
            try:
                time.sleep(seconds)
            finally:
                self._mouse(down << 1, release=True)
            time.sleep(0.15)

        def drag(self, dx: int, dy: int) -> None:
            self._mouse(0x02)
            try:
                time.sleep(0.2)
                self.move(dx, dy)
                time.sleep(0.2)
            finally:
                self._mouse(0x04, release=True)
            time.sleep(0.15)

        def press(self, code: int, action: Callable[[], None]) -> None:
            self._key(code, up=False)
            try:
                action()
            finally:
                self._key(code, up=True)
            time.sleep(0.08)

        def screenshot(self, path: Path, delay: float = 0) -> None:
            """Save the window at 96 DPI, so that its pixels are the game's own."""
            time.sleep(delay)
            area, corner = wintypes.RECT(), wintypes.POINT(0, 0)
            _user32.GetClientRect(self._handle, ctypes.byref(area))
            _user32.ClientToScreen(self._handle, ctypes.byref(corner))
            dpi = _user32.GetDpiForSystem()
            width, height = area.right * 96 // dpi, area.bottom * 96 // dpi
            screen = _user32.GetDC(None)
            memory = _gdi32.CreateCompatibleDC(screen)
            bitmap = _gdi32.CreateCompatibleBitmap(screen, width, height)
            previous = _gdi32.SelectObject(memory, bitmap)
            _gdi32.SetStretchBltMode(memory, 4)
            source = (screen, corner.x, corner.y, area.right, area.bottom)
            _gdi32.StretchBlt(memory, 0, 0, width, height, *source, 0x00CC0020)
            _gdi32.SelectObject(memory, previous)
            pixels = ctypes.create_string_buffer(width * height * 4)
            layout = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            info = ctypes.create_string_buffer(layout + bytes(16))
            _gdi32.GetDIBits(memory, bitmap, 0, height, pixels, info, 0)
            _gdi32.DeleteObject(bitmap)
            _gdi32.DeleteDC(memory)
            _user32.ReleaseDC(None, screen)
            path.write_bytes(png(width, height, pixels.raw))

    def run(pid: int, commands: list[str]) -> None:
        window = GameWindow(pid)
        window.activate()
        for command in commands:
            name, _, value = command.partition(":")
            match name:
                case "at":
                    window.at(*pair(value))
                case "move":
                    window.move(*pair(value))
                case "drag":
                    window.drag(*pair(value))
                case "click" | "rclick":
                    window.click(float(value or 0.08), 0x02 if name == "click" else 0x08)
                case "key":
                    code, rest = key_and(value)
                    seconds = float(rest or 0.08)
                    window.press(code, partial(time.sleep, seconds))
                case "hold":
                    code, rest = key_and(value)
                    window.press(code, partial(window.screenshot, Path(rest), delay=0.7))
                case "text":
                    for char in value:
                        code, _ = key_and("space" if char == " " else char)
                        window.press(code, partial(time.sleep, 0.08))
                case "shot":
                    window.screenshot(Path(value))
                case "wait":
                    time.sleep(float(value))
                case "second-copy":
                    if not release_instance_mutex(pid):
                        raise SystemExit("the game's mutex was not found")
                case _:
                    raise SystemExit(f"unknown command: {command}")


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    if sys.platform == "win32":
        run(int(sys.argv[1]), sys.argv[2:])
        return 0
    else:
        print("this tool works on Windows only", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
