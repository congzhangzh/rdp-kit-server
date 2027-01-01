"""One session on two virtual screens, as an ordinary user (test/system/inside.sh):

    python session.py <the server's folder> <the app's client folder> <out folder>

Screen :98 is the computer: a full-screen window with a text field, and our server with the login of the account
(PAM). Screen :99 is where the person sits: first the app's own window, then the app's client, connected to the
server. Checked with pictures of :99 and keys pressed on :99 only. The keys have to arrive in the text field on :98,
and the window there changes its colour at Enter, which has to be seen on :99. Standard library and the system's own
X11 libraries; run by the app's Python, which has Tk.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

PORT = 13390  # inside the container
USER, PASSWORD = "tester", "system-test-pw"
BEFORE, AFTER = (32, 96, 192), (32, 160, 64)  # the window's colour, and its colour after Enter
WORDS = "typed over rdp 42"
PROGRAM = f"""
import sys, tkinter as tk
from pathlib import Path
root = tk.Tk()
root.geometry(f"{{root.winfo_screenwidth()}}x{{root.winfo_screenheight()}}+0+0")
root.configure(bg="#%02x%02x%02x" % {BEFORE})
field = tk.Entry(root, font=("sans", 24))
field.pack(pady=40)
def enter(_event):
    Path(sys.argv[1]).write_text(field.get(), encoding="utf-8")
    root.configure(bg="#%02x%02x%02x" % {AFTER})
field.bind("<Return>", enter)
def tick(n=0):  # something that moves, so pictures keep coming
    clock.configure(text=str(n))
    field.focus_force()
    root.after(250, tick, n + 1)
clock = tk.Label(root, font=("sans", 24))
clock.pack()
tick()
root.mainloop()
"""


class Screen:
    """A virtual screen: its picture, its windows' names and keys pressed on it."""

    def __init__(self, number: int, width: int, height: int, out: Path) -> None:
        self.name, self.size, self.started = f":{number}", (width, height), []
        log = (out / f"screen-{number}.log").open("w", encoding="utf-8")
        env = {**os.environ, "XDG_RUNTIME_DIR": f"/tmp/run-{number}"}
        if shutil.which("Xvfb"):
            self.started.append(subprocess.Popen(
                ["Xvfb", self.name, "-noreset", "-screen", "0", f"{width}x{height}x24"], stdout=log, stderr=log))
        else:
            os.makedirs(env["XDG_RUNTIME_DIR"], mode=0o700)
            self.started.append(subprocess.Popen(
                ["weston", "--backend=headless", f"--socket=w{number}", f"--width={width}", f"--height={height}",
                 "--idle-time=0"], stdout=log, stderr=log, env=env))
            wait(lambda: Path(env["XDG_RUNTIME_DIR"], f"w{number}").exists(), 20)
            self.started.append(subprocess.Popen(
                ["Xwayland", self.name, "-noreset", "-geometry", f"{width}x{height}"], stdout=log, stderr=log,
                env={**env, "WAYLAND_DISPLAY": f"w{number}"}))
        self.x, self.tst = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXtst.so.6")
        pointer, number_ = ctypes.c_void_p, ctypes.c_ulong
        for function, result, arguments in (
                ("XOpenDisplay", pointer, [ctypes.c_char_p]), ("XDefaultRootWindow", number_, [pointer]),
                ("XGetImage", pointer, [pointer, number_, *[ctypes.c_int] * 2, *[ctypes.c_uint] * 2, number_,
                                        ctypes.c_int]),
                ("XQueryTree", ctypes.c_int, [pointer, number_, *[pointer] * 4]),
                ("XFetchName", ctypes.c_int, [pointer, number_, pointer]),
                ("XStringToKeysym", number_, [ctypes.c_char_p]),
                ("XKeysymToKeycode", ctypes.c_ubyte, [pointer, number_]),
                ("XSync", ctypes.c_int, [pointer, ctypes.c_int])):
            getattr(self.x, function).restype, getattr(self.x, function).argtypes = result, arguments
        self.tst.XTestFakeKeyEvent.argtypes = [pointer, ctypes.c_uint, ctypes.c_int, number_]
        self.tst.XTestFakeButtonEvent.argtypes = [pointer, ctypes.c_uint, ctypes.c_int, number_]
        self.tst.XTestFakeMotionEvent.argtypes = [pointer, *[ctypes.c_int] * 3, number_]
        self.display = wait(lambda: self.x.XOpenDisplay(self.name.encode()), 20)
        if not self.display:
            sys.exit(f"the virtual screen {self.name} did not start")
        self.root = self.x.XDefaultRootWindow(self.display)

    def picture(self) -> bytes:
        """The screen's pixels, four bytes each: blue, green, red, nothing."""
        width, height = self.size
        image = self.x.XGetImage(self.display, self.root, 0, 0, width, height, 0xFFFFFFFF, 2)
        data = ctypes.cast(image + 16, ctypes.POINTER(ctypes.c_void_p))[0]  # XImage: four ints, then the data
        pixels = ctypes.string_at(data, width * height * 4)
        self.x.XFree(ctypes.c_void_p(data))
        self.x.XFree(ctypes.c_void_p(image))
        return pixels

    def share(self, colour: tuple[int, int, int]) -> float:
        """How much of the screen has about that colour (a video codec moves it a little)."""
        pixels = self.picture()
        seen = [pixels[i:i + 3] for i in range(0, len(pixels), 4 * 97)]
        near = sum(all(abs(p[2 - i] - colour[i]) <= 12 for i in range(3)) for p in seen)
        return near / len(seen)

    def save(self, path: Path) -> None:
        width, height = self.size
        pixels = self.picture()
        rows = bytearray()
        for y in range(height):
            row, line = bytearray(width * 3), pixels[y * width * 4:(y + 1) * width * 4]
            row[0::3], row[1::3], row[2::3] = line[2::4], line[1::4], line[0::4]
            rows += b"\0" + row

        def part(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        path.write_bytes(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                         + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))

    def names(self, window: int = 0) -> list[str]:
        """The names of all windows."""
        window = window or self.root
        root, parent, children, count = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p(), ctypes.c_uint()
        name, found = ctypes.c_char_p(), []
        if self.x.XFetchName(self.display, window, ctypes.byref(name)) and name.value:
            found.append(name.value.decode("utf-8", "replace"))
        if self.x.XQueryTree(self.display, window, *map(ctypes.byref, (root, parent, children, count))) and count.value:
            for child in ctypes.cast(children, ctypes.POINTER(ctypes.c_ulong))[:count.value]:
                found += self.names(child)
        return found

    def click(self, x: int, y: int) -> None:
        self.tst.XTestFakeMotionEvent(self.display, 0, x, y, 0)
        for down in (1, 0):
            self.tst.XTestFakeButtonEvent(self.display, 1, down, 0)
        self.x.XSync(self.display, 0)

    def type(self, text: str) -> None:
        for letter in text:
            name = {" ": "space", "\n": "Return"}.get(letter, letter)
            code = self.x.XKeysymToKeycode(self.display, self.x.XStringToKeysym(name.encode()))
            for down in (1, 0):
                self.tst.XTestFakeKeyEvent(self.display, code, down, 0)
                self.x.XSync(self.display, 0)
                time.sleep(0.03)

    def end(self) -> None:
        for program in reversed(self.started):
            program.terminate()
            program.wait(10)


def wait(what, seconds: float):
    """What it gives as soon as that is true, or its last answer when the time is over."""
    end = time.monotonic() + seconds
    while not (answer := what()) and time.monotonic() < end:
        time.sleep(0.25)
    return answer


def listens() -> bool:
    with socket.socket() as s:
        s.settimeout(2)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main() -> int:
    server, client, out = (Path(a) for a in sys.argv[1:4])
    results = (out / "session.txt").open("w", encoding="utf-8")

    def check(name: str, ok: object, detail: str = "") -> None:
        line = f"{'PASS' if ok else 'FAIL'}  {name}{f'  ({detail})' if detail else ''}"
        for stream in (sys.stdout, results):
            print(line, file=stream, flush=True)
        good.append(bool(ok))

    def start(name: str, *command: str | Path, **env: str) -> subprocess.Popen:
        log = (out / f"{name}.log").open("w", encoding="utf-8")
        return subprocess.Popen([str(c) for c in command], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                env={**os.environ, "WLOG_LEVEL": "INFO", **env})

    def ends(program: subprocess.Popen) -> int | None:
        """Its exit code after a polite request to end, None when that took more than 15 seconds."""
        program.send_signal(signal.SIGTERM)
        try:
            return program.wait(15)
        except subprocess.TimeoutExpired:
            program.kill()
            return None

    good: list[bool] = []
    hub = Path("/tmp/hub")
    hub.mkdir()
    for name, *words in (("freerdp-shadow-sesman", "--help"), ("freerdp-session-hub", "key", hub)):
        said = subprocess.run([server / "bin" / name, *words], stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=20)
        check(f"{name} starts", said.returncode == 0, f"exit {said.returncode}")
    # 1280x1024 on purpose: Xvfb 26.1 (Arch Linux, 2026-12) says its monitor has that size whatever -screen says, and
    # our server, which goes by the monitor, then asks a smaller screen for a picture it can't give and shows black
    computer, seat = Screen(98, 1280, 1024, out), Screen(99, 1280, 1024, out)

    app = start("app", sys.executable, "-m", "rdp_kit_client", DISPLAY=seat.name)
    named = wait(lambda: [n for n in seat.names() if n.startswith("RDP Kit Client")], 30)
    check("the app opens its window", named, named[0] if named else "no window")
    time.sleep(1)
    seat.save(out / "app.png")
    app.kill()
    app.wait(10)

    typed = Path("/tmp/typed.txt")
    window = start("window", sys.executable, "-c", PROGRAM, typed, DISPLAY=computer.name)
    check("a program runs on the computer's screen", wait(lambda: computer.share(BEFORE) > 0.5, 20))
    shadow = start("server", server / "bin" / "freerdp-shadow-cli", "/bind-address:127.0.0.1", f"/port:{PORT}",
                   "/sec:tls", DISPLAY=computer.name)
    check("the server starts and listens", wait(listens, 20) and shadow.poll() is None)
    viewer = start("client", client / "sdl-freerdp", f"/v:127.0.0.1:{PORT}", f"/u:{USER}", f"/p:{PASSWORD}",
                   "/cert:ignore", "/sec:tls", DISPLAY=seat.name)
    share = 0.0

    def seen(colour: tuple[int, int, int]) -> bool:
        nonlocal share
        share = seat.share(colour)
        return share > 0.3 or viewer.poll() is not None

    wait(lambda: seen(BEFORE), 40)
    check("the app's client logs in and shows the computer's screen", share > 0.3 and viewer.poll() is None,
          f"{share:.0%} of the picture has the window's colour")
    seat.save(out / "picture.png")
    seat.click(512, 600)
    time.sleep(1)
    seat.type(WORDS + "\n")
    wait(typed.exists, 10)
    got = typed.read_text(encoding="utf-8") if typed.exists() else ""
    check("keys typed there reach the program on the computer", got == WORDS, repr(got))
    wait(lambda: seen(AFTER), 10)
    check("and what they changed is seen there", share > 0.3, f"{share:.0%} of the picture has the new colour")
    seat.save(out / "typed.png")
    code = ends(viewer)
    check("the client ends when asked", code is not None and code != -signal.SIGSEGV, f"exit {code}")
    check("the server goes on without it", wait(listens, 5) and shadow.poll() is None)
    code = ends(shadow)
    check("the server ends when asked, and its port is closed", code in (0, -signal.SIGTERM) and not listens(),
          f"exit {code}")
    window.kill()
    computer.end()
    seat.end()
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
