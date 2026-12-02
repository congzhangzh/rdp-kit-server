"""Every command the tool prints can be pasted as it is (the product owner, 2026-12-01): through
uvx it says "uvx rdp-kit-server …", from a `uv tool install` "rdp-kit-server …" (TOOL)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import rdp_kit_server

SRC = Path(rdp_kit_server.__file__).parent
COMMAND = re.compile(r'(?<![\w/{-])(?:uvx )?rdp-kit-server (install|uninstall|doctor|desktop|allow|deny|rollback)\b')


def test_no_printed_command_is_written_out_by_hand():
    found = []
    for path in sorted(SRC.glob("*.py")):
        if path.name == "__init__.py":
            continue
        in_doc = False
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            s = line.strip()
            quotes = s.count('"""')
            if in_doc or s.startswith('"""'):
                if quotes == 1:
                    in_doc = not in_doc
                continue
            if s.startswith("#") or "_TEXT = " in s or s.startswith('f"# '):
                continue  # comments, and the comment lines written into the camera's files
            for m in COMMAND.finditer(line):
                found.append(f"{path.name}:{n}: {m.group(0)}")
    assert found == []


def test_the_prefix_follows_how_it_was_run(monkeypatch):
    monkeypatch.setattr(sys, "prefix", "/home/a/.cache/uv/archive-v0/xyz")
    assert rdp_kit_server._tool() == "uvx rdp-kit-server"
    monkeypatch.setattr(sys, "prefix", "/home/a/.local/share/uv/tools/rdp-kit-server")
    assert rdp_kit_server._tool() == "rdp-kit-server"
    monkeypatch.setattr(sys, "prefix", r"C:\Users\a\AppData\Roaming\uv\tools\rdp-kit-server")
    assert rdp_kit_server._tool() == "rdp-kit-server"
