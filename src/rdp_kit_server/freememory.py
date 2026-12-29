"""Linux's session manager: --free-memory-after <minutes>, off by default.

Once nobody was connected for so many minutes, the user's shadow server gives the memory of its
picture back (the buffers it shares with GNOME, up to 16 whole pictures for each screen); the desktop
and its programs go on, and the next client gets a new picture. GNOME only so far.

The session manager (FreeRDP newer than release-20261228.2) takes `--free-memory-after <minutes>` and starts each
user's shadow server with it. An install stops the ones nobody uses, so they start again with it; one in
use keeps what it was started with. The unit has the option only when it is on. The record keeps the
minutes (free_memory_after; 0 = off, the default): an update keeps them, 0 turns it off. A session
manager without the option: refused, never ignored.
"""

from __future__ import annotations

import argparse
import re

MOST = 7 * 24 * 60  # a week, the session manager's own limit
OPTION = re.compile(r"[ \t]--free-memory-after[ \t]+\S+")
SESMAN_BINARY = re.compile(r"\S*freerdp-shadow-sesman(?=\s|$)")
MISSING = ("this host's session manager can't give memory back (its --help has no --free-memory-after): install a "
           "newer kit host (a newer rdp-kit-server carries it), or --free-memory-after 0")
ELSEWHERE = "--free-memory-after is for the Linux session manager (--mode sesman)"
NOTHING_ELSEWHERE = ("--free-memory-after 0: nothing to turn off: only the Linux session manager has it")
RUNNING = "a desktop with somebody connected now takes the choice at the next start of its server"
HELP = ("Linux session manager: once nobody was connected for so many minutes, give the memory of the picture back; "
        "the desktop and its programs go on, and the next "
        "connection gets a new picture. GNOME only so far. Off by default; 0 turns it off")


def minutes(text: str) -> int:
    """The option's value: whole minutes, 0 (off) to a week."""
    if not re.fullmatch(r"[0-9]{1,5}", text) or int(text) > MOST:
        raise argparse.ArgumentTypeError(f"{text!r}: whole minutes, 0 (off) to {MOST} (a week)")
    return int(text)


def with_free(text: str, after: int) -> str:
    """The session manager's unit with `--free-memory-after <minutes>` just after its path, or without
    any (0): an earlier one taken out first, before its "--"."""
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if line.startswith("ExecStart="))
    head, sep, tail = lines[start].partition(" -- ")
    head = OPTION.sub("", head)
    if after:
        head = SESMAN_BINARY.sub(lambda m: f"{m[0]} --free-memory-after {after}", head, count=1)
    lines[start] = head + sep + tail
    return "\n".join(lines)


def name_of(after: int) -> str:
    return f"after {after} minute{'' if after == 1 else 's'} without a connection" if after else "never"


def words(after: int) -> str:
    """status's and doctor's settings line."""
    return f"the picture's memory is given back {name_of(after)} (GNOME)"


def now_line(after: int) -> str:
    return f"== the picture's memory is given back: {name_of(after)}" + (" (GNOME only so far)" if after else "")
