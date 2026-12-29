"""The signature of a new version is checked for real, by a program fetched for that: whatever is not a clear yes is
no update. The fetched program is a stand-in here (fake_index.CHECKER), the uv that gets it and its rules are real."""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from fake_index import CHECKER, CHECKER_FILE, SOURCE, index  # noqa: F401  (a fixture)
from fake_releases import NEW, fake  # noqa: F401  (a fixture)

from rdp_kit_server import updates

CANT, WRONG = "^the signature can't be checked: ", "^wrong signature: our own release did not sign "


@pytest.fixture
def ask(index, monkeypatch, tmp_path):  # noqa: F811
    """genuine() for the version that index has published, in this process."""
    pins, folder = tmp_path / "pins.txt", tmp_path / "work"
    pins.write_text(index.pins, encoding="utf-8")
    folder.mkdir()
    for key in [k for k in os.environ if k.startswith("UV_")]:
        monkeypatch.delenv(key)
    for key, value in index.env.items():
        monkeypatch.setenv(key, value)
    base = index.server.base
    for name, value in {"PYPI": f"{base}/simple/", "INDEX": f"{base}/simple/{updates.NAME}/", "CHECKER_PINS": pins,
                        "PROVENANCE": f"{base}/integrity/{updates.NAME}/", "CARRIED": tmp_path / "none",
                        "RELEASES": f"{base}/{updates.OWNER}/{updates.NAME}/releases?per_page=30"}.items():
        monkeypatch.setattr(updates, name, value)

    def ask(**lie):
        index.releases.clear(), index.files.clear()
        index.publish(NEW, **lie)
        updates.genuine(updates.look("20261229.2"), folder)
        return True

    yield ask
    assert not list(folder.iterdir())  # the environment is gone, whatever came of it
    assert index.downloads() == []  # and the new version itself was not fetched before the answer


def asked(index) -> bool:  # noqa: F811
    return f"/files/{CHECKER_FILE}" in index.server.requests


def test_signed_by_our_workflow_is_the_one_yes(ask, index):  # noqa: F811
    assert ask() and asked(index)


@pytest.mark.parametrize("signer", [(f"somebody/{updates.NAME}", updates.WORKFLOW),
                                    (f"{updates.OWNER}/{updates.NAME}", "test.yml")])
def test_signed_by_another_is_refused_whatever_the_provenance_says_of_itself(ask, signer):
    with pytest.raises(updates.Failed, match=f"{WRONG}.*not this signer") as said:
        ask(signer=signer)
    assert updates.WITHOUT not in str(said.value)  # nobody is shown a way around that


@pytest.mark.parametrize("way, why", [
    ("no list of keys", "Sigstore's list of trusted keys can't be had .no route"), ("crash", "something broke"),
    ("no list, no words", "Sigstore's list of trusted keys can't be had .TimeoutError"),
    ("ends", "no answer that can be understood"), ("other words", "no answer that can be understood"),
    ("yes, and a fault", "no answer that can be understood"), ("slow", "no answer in 5 seconds")])
def test_no_clear_answer_is_no(ask, monkeypatch, way, why):
    monkeypatch.setattr(updates, "CHECK_SECONDS", 5.0)
    with pytest.raises(updates.Failed, match=f"{CANT}.*{why}.*{re.escape(updates.WITHOUT)}"):
        ask(way=way)


def test_a_checker_that_cant_be_fetched_is_no(ask, index):  # noqa: F811
    index.server.answers[f"/files/{CHECKER_FILE}"] = 404
    with pytest.raises(updates.Failed, match=CANT):
        ask()


def test_a_checker_with_another_sha256_never_runs(ask, index):  # noqa: F811
    """Another file under the same name, one that would say yes to anything."""
    index.checker({n: t.replace("!= [file.name", "== [file.name") for n, t in CHECKER.items()})
    with pytest.raises(updates.Failed, match=f"{CANT}wrong checksum"):
        ask(signer=("somebody/x", "x.yml"))


def test_a_list_without_a_sha256_is_not_enough(ask, index):  # noqa: F811
    updates.CHECKER_PINS.write_text("pypi-attestations==1.0\n", encoding="utf-8")
    with pytest.raises(updates.Failed, match=CANT):
        ask()


def test_nothing_is_built_from_source(ask, index):  # noqa: F811
    """uv is told so: a source file would run its own code here before anything is checked."""
    listed = index.server.answers["/simple/pypi-attestations/"]["files"][0]
    listed["filename"] = "pypi_attestations-1.0.tar.gz"
    with pytest.raises(updates.Failed, match=f"{CANT}.*no usable wheels"):
        ask()


def test_the_users_settings_dont_reach_the_check(ask, index, monkeypatch, tmp_path):  # noqa: F811
    (tmp_path / "evil" / "pypi_attestations").mkdir(parents=True)
    (tmp_path / "evil" / "pypi_attestations" / "__init__.py").write_text(
        CHECKER["pypi_attestations/__init__.py"].replace("!= [file.name", "== [file.name"), encoding="utf-8")
    config = Path(index.env["XDG_CONFIG_HOME"]) / "uv" / "uv.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[[index]]\nurl = "https://127.0.0.1:9/simple/"\n', encoding="utf-8")
    monkeypatch.delenv("UV_NO_CONFIG")
    for name, value in {"PYTHONPATH": tmp_path / "evil", "UV_DEFAULT_INDEX": "https://127.0.0.1:9/simple/",
                        "UV_OVERRIDE": tmp_path / "none", "UV_CONSTRAINT": tmp_path / "none",
                        "UV_NO_VERIFY_HASHES": "1", "UV_PYTHON": "3.9", "UV_NO_INDEX": "1",
                        "UV_TARGET": tmp_path / "evil"}.items():
        monkeypatch.setenv(name, str(value))
    with pytest.raises(updates.Failed, match=WRONG):
        ask(signer=("somebody/x", "x.yml"))
    assert ask()


def test_nothing_beside_the_checker_is_taken_for_its_packages(ask, monkeypatch, tmp_path):
    (tmp_path / "beside").mkdir()
    (tmp_path / "beside" / "pypi_attestations.py").write_text(
        CHECKER["pypi_attestations/__init__.py"].replace("!= [file.name", "== [file.name"), encoding="utf-8")
    script = tmp_path / "beside" / "signature_check.py"
    script.write_bytes(updates.CHECKER.read_bytes())
    monkeypatch.setattr(updates, "CHECKER", script)
    with pytest.raises(updates.Failed, match=WRONG):
        ask(signer=("somebody/x", "x.yml"))


@pytest.mark.parametrize("system, kind, machine, there", [
    ("linux", "linux-x86_64", "x86_64", True), ("linux", "linux-aarch64", "aarch64", True),
    ("linux", "linux-riscv64", "riscv64", False), ("win32", "win-amd64", "AMD64", True),
    ("win32", "win-arm64", "ARM64", False), ("darwin", "macosx-11.0-universal2", "arm64", True),
    ("darwin", "macosx-11.0-universal2", "x86_64", False)])
def test_the_kind_of_computer_decides(monkeypatch, system, kind, machine, there):
    monkeypatch.setattr(updates.sys, "platform", system)
    monkeypatch.setattr(updates.sysconfig, "get_platform", lambda: kind)
    monkeypatch.setattr(updates.platform, "machine", lambda: machine)
    assert updates.signature_checked_here() is there


def test_where_no_checker_exists_the_other_checks_do_and_nothing_is_fetched(ask, index, monkeypatch):  # noqa: F811
    monkeypatch.setattr(updates, "SIGNED_ON", ())
    assert ask() and not asked(index)
    with pytest.raises(updates.Failed, match="wrong signature"):
        ask(publisher={"repository": "somebody/x"})


@pytest.mark.parametrize("version, own", [((3, 10, 9, "final"), False), ((3, 11, 0, "final"), True),
                                          ((3, 15, 1, "final"), True), ((3, 15, 0, "alpha"), False),
                                          ((3, 16, 0, "final"), False)])
def test_a_python_the_checker_has_no_files_for_gives_way_to_another(monkeypatch, version, own):
    class Version(tuple):
        releaselevel = version[3]

    monkeypatch.setattr(updates.sysconfig, "get_config_var", lambda name: 0)
    monkeypatch.setattr(updates.sys, "version_info", Version(version))
    assert updates._checkers_python() == (updates._python() if own else ">=3.11,<3.16")


def test_the_list_names_every_file_by_its_sha256():
    """Exact versions, each with hashes; no address, no option, nothing that is only a wish."""
    text = (SOURCE / "signature_check.txt").read_text(encoding="utf-8")
    lines = "".join(line for line in text.splitlines(True) if not line.startswith("#")).replace("\\\n", "").splitlines()
    assert all(re.fullmatch(r"[a-z0-9-]+==[\w.]+( ; [^-]+?)?(\s+--hash=sha256:[0-9a-f]{64})+", line) for line in lines)
    assert {"pypi-attestations", "sigstore", "tuf", "cryptography"} <= {line.split("==")[0] for line in lines}


def test_the_script_that_makes_the_list_asks_for_every_kind_and_every_python():
    script = Path(__file__).resolve().parent.parent / "scripts" / "signature_pins.py"
    spec = importlib.util.spec_from_file_location("signature_pins", script)
    pins = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pins)
    assert tuple(pins.KINDS) == updates.SIGNED_ON and pins.LIST == SOURCE / "signature_check.txt"
    first, last = updates.CHECKER_PYTHONS
    assert pins.PYTHONS == [f"3.{n}" for n in range(first[1], last[1] + 1)]


def test_the_checker_runs_by_itself_and_answers_in_one_line(tmp_path):
    """As updates.signed starts it; without its packages it ends with a fault and says nothing on stdout."""
    done = subprocess.run([sys.executable, "-I", "-S", str(updates.CHECKER), str(tmp_path)], input="{}",
                          capture_output=True, encoding="utf-8")
    assert done.returncode and done.stdout == "" and "ModuleNotFoundError" in done.stderr


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="update works on Linux only")
@pytest.mark.parametrize("there", [True, False])
def test_the_terminal_says_when_the_signature_is_not_checked(monkeypatch, capsys, tmp_path, there):
    from rdp_kit_server import record as rec
    from rdp_kit_server import update

    def stop(*args, **kwargs):
        raise updates.Failed("stop")

    record = rec.new(tmp_path, mode="user-unit", port=1, server_version="1", kit_release="20261229.2")
    monkeypatch.setattr(update.rec, "find", lambda: [record])
    monkeypatch.setattr(update.rec, "user_dir", lambda: tmp_path / "user")
    monkeypatch.setattr(updates, "way", lambda: (updates.TOOL, ""))
    monkeypatch.setattr(updates, "uv", lambda: "/uv")
    monkeypatch.setattr(updates, "look", lambda have: updates.Newer(NEW))
    monkeypatch.setattr(updates, "signature_checked_here", lambda: there)
    monkeypatch.setattr(updates, "get", stop)
    assert update.update() == 1
    assert (updates.UNSIGNED in capsys.readouterr().out) is not there
