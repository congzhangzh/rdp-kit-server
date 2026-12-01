"""What an update changes for this computer, from the release notes the wheel carries.

Boss Cong's rule (2026-12-01): notes come from the tool; an update prints what changed for
them, the README and the release page are never a required read. A notes bullet that changes
something for an existing install carries a short sentence for it in an HTML comment, invisible
on the release page (the product owner writes it with the bullet): `<!-- on update: <text> -->`
for every system, `<!-- on update linux: <text> -->` (or windows, macos, a comma-separated list)
for some. An update from version A to B prints the sentences of the sections after A, up to B.
"""

from __future__ import annotations

import re
import textwrap
from pathlib import Path

NOTES = Path(__file__).with_name("RELEASE_NOTES.md")
MARK = re.compile(r"<!--\s*on update(?:\s+([a-z, ]+?))?\s*:\s*(.*?)\s*-->", re.S)


def version_key(version: str) -> tuple[int, int] | None:
    """20261130.14 (or 20261130.14.dev3+g…): (20261130, 14); None for a version not from a tag."""
    m = re.match(r"(\d{8})\.(\d+)", version or "")
    return (int(m[1]), int(m[2])) if m else None


def _bullets(body: str) -> list[str]:
    out: list[str] = []
    for line in body.splitlines():
        if line.startswith("- "):
            out.append(line[2:].strip())
        elif line.startswith("  ") and out:
            out[-1] += " " + line.strip()
    return out


def update_lines(old: str, new: str, system: str, text: str | None = None) -> list[str]:
    """The on-update sentences for `system` (linux, windows, macos) of the sections after `old`
    up to `new`, oldest first. Nothing when `old` isn't a tagged version (a
    record from a source checkout: what changed since is unknown)."""
    since = version_key(old)
    until = version_key(new)
    if not since:
        return []
    if text is None:
        try:
            text = NOTES.read_text(encoding="utf-8")
        except OSError:
            return []
    sections = re.split(r"(?m)^## ", text)[1:]
    found = []
    for section in sections:
        tag, _, body = section.partition("\n")
        key = version_key(tag.strip())
        if not key or key <= since or (until and key > until):
            continue
        for bullet in _bullets(body):
            for mark in MARK.finditer(bullet):
                systems = {s.strip() for s in (mark[1] or "").split(",") if s.strip()}
                if systems and system not in systems:
                    continue
                found.append((key, " ".join(mark[2].split())))
    return [line for _, line in sorted(found, key=lambda kv: kv[0])]


def say_update(old: str, new: str, system: str, say) -> None:
    lines = update_lines(old, new, system)
    if not lines:
        return
    say()
    say(f"What changed for you since {old.split('+')[0]}:")
    for line in lines:
        wrapped = textwrap.wrap(line, 100, initial_indent="  - ", subsequent_indent="    ",
                                break_long_words=False, break_on_hyphens=False)
        for part in wrapped:
            say(part)
