"""README's table "Where it runs" and .github/workflows/systems.yml name the same systems, in every language."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent
TITLES = {"English": "Where it runs", "中文": "支持的系统", "日本語": "動作するシステム",
          "Français": "Où il fonctionne"}
OTHERS = ("Windows", "macOS")  # test.yml's, and the kit's own tests


def _table(title: str) -> dict[str, tuple[str, str, str]]:
    """{system: (x86_64, arm64, remark)}; one row may name several systems."""
    text = (REPO / "README.md").read_text(encoding="utf-8").partition(f"\n## {title}\n")[2].partition("\n## ")[0]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return {system: (x64, arm64, remark) for systems, x64, arm64, remark in rows[2:] for system in systems.split(", ")}


def _jobs() -> dict[str, str]:
    text = (REPO / ".github/workflows/systems.yml").read_text(encoding="utf-8").partition("\njobs:\n")[2]
    return {name: body for name, body in re.findall(r"^  ([\w-]+):\n((?:(?:    .*)?\n)+)", text, re.M)}


def _matrix(job: str) -> set[str]:
    """The systems a job runs on, those of another job's rows by their anchors."""
    anchors = {a: s for body in _jobs().values() for a, s in re.findall(r"- &(\w+) \{system: ([^,]+),", body)}
    body = _jobs()[job].partition("    steps:")[0]
    return set(re.findall(r"\{system: ([^,]+),", body)) | {anchors[a] for a in re.findall(r"\*(\w+)", body)}


def _linux(marks: str) -> tuple[set[str], set[str]]:
    table = {s: row for s, row in _table(TITLES["English"]).items() if not s.startswith(OTHERS)}
    return {s for s, row in table.items() if row[0] in marks}, {s for s, row in table.items() if row[1] in marks}


def test_what_the_workflow_tries_on_x64_is_what_the_table_says_was_tested():
    assert _matrix("linux-x64") == _linux("✅")[0]


def test_what_the_workflow_tries_on_arm64_is_in_the_table_and_not_as_unsupported():
    """–: nobody looked yet. Only Arch Linux has no arm64 to try."""
    assert _matrix("linux-arm64") == _linux("✅–")[1] - {"Arch Linux"}


def test_unsupported_systems_stay_in_the_workflow_with_the_reason_and_do_not_run():
    unsupported = {job: body for job, body in _jobs().items() if "if: false" in body}
    assert set().union(*map(_matrix, unsupported)) == _linux("⛔")[0] == _linux("⛔")[1]
    named = re.compile(r'^    name: "unsupported · [^·]+ · [^·"]{20,}"$', re.M)  # the reason, for who reads the run
    assert all(named.search(body) for body in unsupported.values())
    assert all(row[2] for row in _table(TITLES["English"]).values() if "⛔" in row[:2])  # the reason, for the reader


@pytest.mark.parametrize("language", TITLES)
def test_every_language_has_the_same_table(language):
    def marks(title: str) -> dict:
        return {system: (*row[:2], bool(row[2])) for system, row in _table(title).items()}

    assert marks(TITLES[language]) == marks(TITLES["English"]) != {}


def test_an_old_gnome_is_named_where_the_session_manager_refuses_it():
    from rdp_kit_server import desktop

    least = desktop.NEEDS["gnome"][2][0]
    for system, number in {"Debian 12": 43, "Ubuntu 22.04": 42, "AlmaLinux 9": 40}.items():
        remark = _table(TITLES["English"])[system][2]
        assert number < least and f"GNOME, {number}," in remark and f"GNOME {least} or newer" in remark
