"""Primes "FreeRDP Camera" so that it is a camera before the server writes to it.

install --enable-camera copies this file to /usr/local/lib/rdp-kit-server/camera-prime.py, and a
udev rule runs it there, with the system's python3 (standard library only), each time the device
appears (at every boot); install also runs it once at once. It sets the device's format to the
server's (YUYV 1280x720 at 30 fps, FreeRDP's shadow_camera.c:69-71) and v4l2loopback's keep_format:
with exclusive_caps=1, v4l2loopback offers capture only while a writer is attached, unless
keep_format is on (v4l2loopback.c:913-921 of 0.15.4). PipeWire looks at a camera once, when it
appears, so without this a WirePlumber that starts before the server (at boot, with lingering)
never shows the camera to apps that find cameras through PipeWire.

A server older than the one that takes a primed device refuses it (it wants a device that says
OUTPUT), so "off" turns keep_format off again (an update to an older server, uninstall).

Usage: camera-prime.py <device> <width> <height> <fps> | camera-prime.py <device> off
It never stops the device from working: on any failure it says why and exits 1 (udev logs it).
"""

from __future__ import annotations

import os
import struct
import sys

PTR64 = struct.calcsize("P") == 8
FMT_SIZE = 208 if PTR64 else 204  # struct v4l2_format: its union holds pointers (8-aligned on 64-bit)
FMT_PIX = 8 if PTR64 else 4       # where fmt.pix starts in it
PARM_SIZE = 204                   # struct v4l2_streamparm


def _iowr(nr: int, size: int) -> int:
    return (3 << 30) | (size << 16) | (ord("V") << 8) | nr


VIDIOC_S_FMT = _iowr(5, FMT_SIZE)
VIDIOC_S_PARM = _iowr(22, PARM_SIZE)
VIDIOC_G_CTRL = _iowr(27, 8)
VIDIOC_S_CTRL = _iowr(28, 8)
BUF_TYPE_VIDEO_OUTPUT = 2
FIELD_NONE = 1
YUYV = int.from_bytes(b"YUYV", "little")
CID_KEEP_FORMAT = 0x00980900 | 0xF000  # V4L2_CID_USER_BASE | 0xf000: v4l2loopback's first control


OPEN = os.O_RDWR | getattr(os, "O_NONBLOCK", 0)  # O_NONBLOCK: POSIX only


def _ioctl(fd: int, request: int, arg: bytes | bytearray) -> None:
    """fcntl is POSIX only: imported where an ioctl runs (Linux), so that the package imports on
    Windows and macOS too (rdp-kit-server's camera module imports this one there)."""
    import fcntl

    fcntl.ioctl(fd, request, arg)


def keep_format(fd: int, on: bool) -> None:
    _ioctl(fd, VIDIOC_S_CTRL, struct.pack("<Ii", CID_KEEP_FORMAT, 1 if on else 0))


def primed(device: str) -> bool | None:
    """Whether keep_format is on; None when the device can't tell (not v4l2loopback, no access)."""
    try:
        fd = os.open(device, OPEN)
    except OSError:
        return None
    try:
        ctrl = bytearray(struct.pack("<Ii", CID_KEEP_FORMAT, 0))
        _ioctl(fd, VIDIOC_G_CTRL, ctrl)
        return struct.unpack("<Ii", ctrl)[1] != 0
    except OSError:
        return None
    finally:
        os.close(fd)


def prime(device: str, width: int, height: int, fps: int) -> str:
    """The format, then keep_format on; what happened, in one line. OSError when it can't."""
    fd = os.open(device, OPEN)
    try:
        fmt = bytearray(FMT_SIZE)
        struct.pack_into("<I", fmt, 0, BUF_TYPE_VIDEO_OUTPUT)
        struct.pack_into("<6I", fmt, FMT_PIX, width, height, YUYV, FIELD_NONE, width * 2, width * height * 2)
        try:
            _ioctl(fd, VIDIOC_S_FMT, fmt)
        except OSError as e:  # a writer (the server) holds it: its format counts, keep it
            keep_format(fd, True)
            return f"{device}: in use ({e.strerror}): keep_format on, with the format it has"
        got = struct.unpack_from("<3I", fmt, FMT_PIX)
        if got != (width, height, YUYV):
            keep_format(fd, True)  # it keeps one already (a reader holds it): it stays a camera
            return f"{device}: keeps {got[0]}x{got[1]}, not {width}x{height}: keep_format on"
        parm = bytearray(PARM_SIZE)
        struct.pack_into("<I", parm, 0, BUF_TYPE_VIDEO_OUTPUT)
        struct.pack_into("<2I", parm, 12, 1, fps)  # parm.output.timeperframe
        try:
            _ioctl(fd, VIDIOC_S_PARM, parm)
        except OSError:
            pass  # only the rate readers are told
        keep_format(fd, True)
    finally:
        os.close(fd)
    return f"{device}: YUYV {width}x{height} at {fps} fps, keep_format on: a camera from now on"


def unprime(device: str) -> str:
    fd = os.open(device, OPEN)
    try:
        keep_format(fd, False)
    finally:
        os.close(fd)
    return f"{device}: keep_format off"


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 3 and argv[2] == "off":
            print(f"camera-prime: {unprime(argv[1])}")
        elif len(argv) == 5:
            print(f"camera-prime: {prime(argv[1], int(argv[2]), int(argv[3]), int(argv[4]))}")
        else:
            print(__doc__.split("Usage: ", 1)[1].split("\n", 1)[0], file=sys.stderr)
            return 2
    except (OSError, ValueError) as e:
        print(f"camera-prime: {argv[1]}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
