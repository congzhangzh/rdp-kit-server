"""A doctor line: what was checked, how it is, and what to do about it."""

from __future__ import annotations

from dataclasses import dataclass

OK, FIX, INFO, OFF = "ok", "fix", "info", "off"


@dataclass
class Check:
    id: str  # stable, for --json and the tests: installed, running, port...
    status: str  # OK | FIX | INFO | OFF (not installed, not applicable)
    text: str
    fix: str = ""
