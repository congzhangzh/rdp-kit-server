"""A doctor line: what was checked, how it is, and what to do about it."""

from __future__ import annotations

from dataclasses import dataclass

# WARN: it works, but not the safe way (e.g. a listener other computers reach); not a failure
OK, FIX, WARN, INFO, OFF = "ok", "fix", "warn", "info", "off"


@dataclass
class Check:
    id: str  # stable, for --json and the tests: installed, running, port...
    status: str  # OK | FIX | WARN | INFO | OFF (not installed, not applicable)
    text: str
    fix: str = ""
    note: str = ""  # a second line said with it whatever its status (no arrow: not a fix)
