"""Looking for a newer version: one request when asked, none otherwise, and never fooled by the answer."""

import json
import subprocess
import sys
import time

import pytest
from fake_releases import HAVE, NEW, fake, release  # noqa: F401  (fake: a fixture)

from rdp_kit_server import updates


def listed(*releases):
    return [release(updates.NAME, *r) if isinstance(r, tuple) else release(updates.NAME, r) for r in releases]


# --- the numbers and the list -------------------------------------------------------------


@pytest.mark.parametrize("text, number", [
    ("20261229.3", (20261229, 3)), ("20261229.10", (20261229, 10)), ("20261229.3.post1", None), ("0.0.0", None),
    ("20261229.3.dev2+gabc", None), ("v20261229.3", None), ("20261229.3\n", None), ("", None), ("２0261229.3", None),
])
def test_only_our_numbers_count(text, number):
    assert updates.key(text) == number


def test_the_numbers_are_compared_as_numbers():
    assert updates.newest(listed("20261229.9", "20261229.10", "20261228.99"), "20261229.2").version == "20261229.10"
    assert updates.newest(listed("20261229.9"), "20261229.10") is None


@pytest.mark.parametrize("offered", ["20261229.2", "20261229.1", "20261228.11", "20271229.1.post1", "99999999"])
def test_never_the_same_an_older_or_a_strange_version(offered):
    assert updates.newest(listed(offered), "20261229.2") is None
    assert updates.newest(listed("20261229.2"), "20261229.2.dev3+gabc") is None  # a build of our own
    assert updates.newest(listed("20261229.2"), "0.0.0").version == "20261229.2"


def test_a_draft_a_preview_and_a_release_without_a_file_for_this_system_do_not_count():
    other = release(updates.NAME, "20270101.4") | {"assets": [
        {"name": f"{updates.NAME.replace('-', '_')}-20270101.4-py3-none-manylinux_2_99_x86_64.whl"},
        {"name": "something-20270101.4-py3-none-any.whl"}]}
    found = updates.newest([release(updates.NAME, "20270101.1", draft=True),
                            release(updates.NAME, "20270101.2", prerelease=True), other, *listed(NEW)], HAVE)
    assert found.version == NEW and found.sha256 == "0" * 64


def test_the_plain_file_is_only_for_a_plain_copy(monkeypatch, tmp_path):
    name = f"{updates.NAME.replace('-', '_')}-{NEW}-py3-none-any.whl"
    monkeypatch.setattr(updates, "CARRIED", tmp_path / "none")
    assert updates.fits(name) == 1
    monkeypatch.setattr(updates, "CARRIED", tmp_path)
    assert updates.fits(name) == 0


def test_a_security_repair_in_between_is_named():
    found = updates.newest(listed((NEW, "- A new button."), ("20261229.5", "- **Security: please update.** A hole."),
                                  (HAVE, "- **Security:** an old one")), HAVE)
    assert found.version == NEW and found.security and found.what == "Security: please update. A hole."
    calm = updates.newest(listed((NEW, "- A new button, [here](https://x.example)."), (HAVE, "- Security: old")), HAVE)
    assert not calm.security and calm.what == "A new button, here."


def test_a_line_from_the_list_can_do_nothing_to_a_terminal():
    evil = "- \x1b]0;title\x07\x1b[2J**Good**\u202e news\t<!-- hidden -->\u200b " + "x " * 400
    what = updates.newest(listed((NEW, evil)), HAVE).what
    assert what.startswith("]0;title[2JGood news x x") and what.isprintable() and len(what) <= 200


@pytest.mark.parametrize("answer", [{"message": "no"}, ["text"], [{"no": "tag"}], [None], "x", 3,
                                    [{"tag_name": NEW, "assets": ["x"]}], [{"tag_name": 5, "assets": []}]])
def test_a_wrong_answer_is_no_answer(answer):
    with pytest.raises(updates.Failed):
        updates.newest(answer, HAVE)


# --- the one request --------------------------------------------------------------------------


def test_one_look_is_one_request_that_says_nothing_about_us(fake):  # noqa: F811
    assert updates.look(HAVE).version == NEW
    assert fake.requests == ["/releases"]
    sent = fake.headers[0]
    assert sent["User-Agent"] == updates.NAME
    assert set(sent) == {"Host", "User-Agent", "Accept", "Accept-Encoding", "Connection"}
    assert HAVE not in json.dumps(sent) and sys.platform not in json.dumps(sent)


@pytest.mark.parametrize("answer, words", [
    (404, "answered 404"), (302, "answered 302"), (403, "asked too often"), (b"<html>", "can be read"),
    (b"[" * 200000, "can be read")], ids=["404", "302", "403", "html", "deep"])
def test_a_refusal_a_redirect_and_nonsense_say_so(fake, answer, words):  # noqa: F811
    fake.answers["/releases"] = answer
    with pytest.raises(updates.Failed, match=words):
        updates.look(HAVE)
    assert fake.requests == ["/releases"]  # the redirect was not followed


def test_a_cut_and_an_endless_answer_are_no_answer(fake, monkeypatch):  # noqa: F811
    fake.cut = 100
    with pytest.raises(updates.Failed):
        updates.look(HAVE)
    fake.cut = 0
    monkeypatch.setattr(updates, "MOST", 100)
    with pytest.raises(updates.Failed, match="far more"):
        updates.look(HAVE)


def test_a_certificate_nobody_vouches_for_is_refused(fake, monkeypatch):  # noqa: F811
    monkeypatch.delenv("SSL_CERT_FILE")
    with pytest.raises(updates.Failed, match="(?i)certificate"):
        updates.look(HAVE)
    assert fake.requests == []


def test_nothing_but_https():
    for url in ("http://127.0.0.1:9/releases", "file:///etc/hostname", "ftp://127.0.0.1/x"):
        with pytest.raises(updates.Failed):
            updates.fetch(url)
    for url in (updates.RELEASES, updates.PAGE):
        assert url.startswith(("https://api.github.com/repos/congzhangzh/", "https://github.com/congzhangzh/"))


# --- how it was installed --------------------------------------------------------------------------


@pytest.mark.parametrize("files, prefix, source, installer, kind, command", [
    (["uv-receipt.toml"], "uv/tools/x", None, "uv", updates.TOOL, f"uv tool install {updates.NAME}@latest"),
    ([], "uv/archive-v0/AbC", None, "uv", updates.UVX, f"uvx {updates.NAME}@latest"),
    (["pipx_metadata.json"], "pipx/venvs/x", None, "pip", updates.OTHER, f"pipx upgrade {updates.NAME}"),
    ([], "venv", None, "uv", updates.OTHER, f"uv pip install --upgrade {updates.NAME}"),
    ([], "usr", None, "debian", updates.OTHER, ""),
    (["uv-receipt.toml"], "uv/tools/x", '{"url": "file:///src"}', "uv", updates.OTHER, ""),
])
def test_the_command_goes_the_way_it_was_installed(monkeypatch, tmp_path, files, prefix, source, installer, kind,
                                                   command):
    folder = tmp_path / prefix
    folder.mkdir(parents=True)
    for name in files:
        (folder / name).write_text("", encoding="utf-8")

    class Here:
        def read_text(self, name):
            return {"direct_url.json": source, "INSTALLER": installer + "\n"}.get(name)

    monkeypatch.setattr(sys, "prefix", str(folder))
    monkeypatch.setattr(updates.metadata, "distribution", lambda name: Here())
    assert updates.way() == (kind, command)


def test_pip_names_this_python(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    monkeypatch.setattr(updates.metadata, "distribution",
                        lambda name: type("D", (), {"read_text": lambda s, n: {"INSTALLER": "pip\n"}.get(n)})())
    assert updates.way()[1].endswith(f"-m pip install --upgrade {updates.NAME}") and sys.executable in updates.way()[1]


def test_importing_the_package_loads_no_network_code():
    done = subprocess.run([sys.executable, "-c", "import sys, rdp_kit_server.cli; rdp_kit_server.cli.parser(); "
                           "print('urllib.request' in sys.modules, 'rdp_kit_server.updates' in sys.modules)"],
                          capture_output=True, encoding="utf-8", check=True)
    assert done.stdout.split() == ["False", "False"]


def test_a_hostile_text_takes_no_time():
    begin = time.monotonic()
    updates.plain("[" * 1_000_000)
    assert time.monotonic() - begin < 1
