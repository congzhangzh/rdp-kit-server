"""`rdp-kit-server hub`: the commands, the helper's unit and what is left after leave and uninstall. The program is
a stand-in that notes how it was called; its lines are copied from the real one (freerdp-session-hub.c)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("the session hub is Linux only for now", allow_module_level=True)

from rdp_kit_server import bundle, cli, hub, linux
from rdp_kit_server import record as rec

PROGRAM = """#!/bin/sh
echo "$@" >> "$(dirname "$0")/calls"
[ "$1" = --ours ] && shift 2
case $1 in
key) echo k > "$2/line.key"; echo 5b3d ;;
invite) echo c0de ;;
devices) echo "482 913 007  office                           computer" ;;
join) [ "$4" = 3399 ] && { echo "The hub's list is full." >&2; exit 1; }
    echo k > "$2/line.key"; printf 'f1\\n482913007\\n' > "$2/hub"
    printf 'joined as office (482 913 007)\\nkey 5b3d\\n' ;;
name) echo "this device is now cellar (482 913 007)" ;;
leave) [ "$4" = 3398 ] && { echo "The hub at h does not answer." >&2; exit 1; }; rm "$2/hub" ;;
esac
"""


def put_program(folder):
    (folder / "bin").mkdir(parents=True, exist_ok=True)
    program = folder / "bin" / hub.NAME
    program.write_text(PROGRAM, encoding="utf-8")
    program.chmod(0o755)
    return folder / "bin" / "calls"


@pytest.fixture
def here(monkeypatch, tmp_path):
    """A user-unit server installed in a home of its own; systemctl and journalctl are noted, not run."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(rec, "system_dir", lambda: tmp_path / "system")
    monkeypatch.setattr(hub, "STATE", tmp_path / "var" / "rdp-kit-hub")
    monkeypatch.setattr(linux, "SYSTEM_UNITS", tmp_path / "units")
    monkeypatch.setattr(bundle, "SERVER", tmp_path / "bundle")
    put_program(tmp_path / "bundle")

    class Here:
        asked = ()
        journal = "00:00:01.000Z the hub knows this device\n"
        active = "active"
        root = tmp_path
        calls = put_program(linux.user_opt())

        def install(self, **more):
            record = rec.new(rec.user_dir(), mode="user-unit", port=3388, server_version="1", kit_release="k", **more)
            record.save()

    box = Here()
    box.asked = []
    real = hub.run

    def run(cmd, **how):
        if cmd[0] not in ("systemctl", "journalctl"):
            return real(cmd, **how)
        box.asked.append(" ".join(cmd))
        return subprocess.CompletedProcess(cmd, 0, box.journal if cmd[0] == "journalctl" else box.active, "")

    monkeypatch.setattr(hub, "run", run)
    return box


def left(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_place():
    assert hub.place("hub.example") == ("hub.example", 3395)
    assert hub.place("192.0.2.7:3391") == ("192.0.2.7", 3391)
    assert hub.place("[2001:db8::7]:9") == ("2001:db8::7", 9)
    assert hub.place("2001:db8::7") == ("2001:db8::7", 3395)
    for wrong in ("-x", "a b", "h:99999", ""):
        with pytest.raises(hub.Stop):
            hub.place(wrong)


def test_a_copy_without_the_program_says_so_in_one_line(here, capsys):
    (bundle.SERVER / "bin" / hub.NAME).unlink()
    for command in (["hub"], ["hub", "invite", "app"], ["hub", "join", "h", "c0de"]):
        assert cli.main(command) == 2
        assert capsys.readouterr().out.strip() == f"rdp-kit-server: {hub.NONE_HERE}"
    assert hub.checks() == []


def test_invite(here, capsys):
    assert cli.main(["hub", "invite", "app"]) == 2  # no hub of one's own yet
    (rec.user_dir() / "hub").mkdir(parents=True)
    (rec.user_dir() / "hub" / "line.key").write_text("k", encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["hub", "invite"]) == 2
    out = capsys.readouterr().out
    assert "No code was made" in out and "hub invite computer" in out and "hub invite app" in out
    assert not (bundle.SERVER / "bin" / "calls").exists()
    assert cli.main(["hub", "invite", "computer"]) == 0
    out = capsys.readouterr().out
    assert "uvx rdp-kit-server hub join <hub> c0de" in out and hub.TRUST in out
    assert cli.main(["hub", "invite", "app"]) == 0
    assert "uvx rdp-kit-client hub join <hub> c0de" in capsys.readouterr().out


def test_invite_web(here, capsys):
    (rec.user_dir() / "hub").mkdir(parents=True)
    (rec.user_dir() / "hub" / "line.key").write_text("k", encoding="utf-8")
    calls = bundle.SERVER / "bin" / "calls"
    assert cli.main(["hub", "invite", "web"]) == 2  # no guess
    assert "No link was made" in capsys.readouterr().out and not calls.exists()
    for typed, at in (("hub.example", "hub.example:3395"), ("192.0.2.7:3391", "192.0.2.7:3391"),
                      ("2001:db8::7", "[2001:db8::7]:3395")):
        assert cli.main(["hub", "invite", "web", typed]) == 0
        out = capsys.readouterr().out
        assert calls.read_text(encoding="utf-8").splitlines()[-1] == \
            f"invite {rec.user_dir() / 'hub'} web {at} https://congzhangzh.github.io/freerdp-web/"
        assert "one browser" in out and at in out and "Whoever uses this link" in out
    assert cli.main(["hub", "invite", "web", "h", "--page", "https://p.example/"]) == 0
    assert calls.read_text(encoding="utf-8").splitlines()[-1].endswith("web h:3395 https://p.example/")
    capsys.readouterr()
    assert cli.main(["hub", "invite", "app", "hub.example"]) == 2  # only the link needs it


def test_invite_web_with_an_older_program(here, capsys):
    (rec.user_dir() / "hub").mkdir(parents=True)
    (rec.user_dir() / "hub" / "line.key").write_text("k", encoding="utf-8")
    (bundle.SERVER / "bin" / hub.NAME).write_text(
        "#!/bin/sh\necho 'freerdp-session-hub key <folder>' >&2\nexit 2\n", encoding="utf-8")
    assert cli.main(["hub", "invite", "web", "hub.example"]) == 2
    assert "lets no browsers in yet" in capsys.readouterr().out


def test_an_id_may_be_typed_with_spaces(here):
    (rec.user_dir() / "hub").mkdir(parents=True)
    (rec.user_dir() / "hub" / "line.key").write_text("k", encoding="utf-8")
    assert cli.main(["hub", "remove", "482", "913", "007"]) == 0
    calls = (bundle.SERVER / "bin" / "calls").read_text(encoding="utf-8")
    assert calls.strip() == f"remove {rec.user_dir() / 'hub'} 482 913 007"


def test_join_needs_a_server_the_helper_reaches(here, capsys):
    assert cli.main(["hub", "join", "h", "c0de"]) == 2
    assert "first install the desktop server" in capsys.readouterr().out
    here.install(bind="::1")
    assert cli.main(["hub", "join", "h", "c0de"]) == 2
    assert "install --bind 127.0.0.1" in capsys.readouterr().out
    assert not here.calls.exists() and here.asked == []


def test_join_name_leave(here, capsys):
    here.install()
    assert cli.main(["hub", "join", "hub.example:3391", "c0de"]) == 0
    out = capsys.readouterr().out
    assert "joined as office (482 913 007)" in out and "it starts when you log in" in out and "hub leave" in out
    assert here.calls.read_text(encoding="utf-8").strip().endswith("hub.example 3391 computer c0de")
    unit = (linux.user_units() / hub.UNIT).read_text(encoding="utf-8")
    assert f'"computer" "{rec.user_dir() / "hub-computer"}" "hub.example" "3391" "127.0.0.1" "3388"' in unit
    assert "WantedBy=default.target" in unit and "DynamicUser" not in unit
    assert f"systemctl --user enable {hub.UNIT}" in here.asked
    assert json.loads((rec.user_dir() / "hub.json").read_text(encoding="utf-8"))["id"] == "482913007"
    assert cli.main(["hub", "join", "other", "c0de"]) == 2
    assert "in a hub already: hub.example, as office (482 913 007)" in capsys.readouterr().out
    assert [c.status for c in hub.checks()] == ["ok"]
    assert cli.main(["hub", "name", "cellar"]) == 0
    assert "cellar (482 913 007) at the hub hub.example" in hub.checks()[0].text
    assert cli.main(["hub", "leave"]) == 0
    assert not (linux.user_units() / hub.UNIT).exists() and hub.checks()[0].status == "off"
    assert left(rec.user_dir()) == ["hub-computer/line.key", "install.json"]  # the key: the same ID next time


def test_a_refused_join_leaves_nothing(here):
    here.install()
    before = left(here.root)
    assert cli.main(["hub", "join", "h:3399", "c0de"]) == 1
    assert [p for p in left(here.root) if not p.endswith("/calls")] == before
    assert here.asked == []


def test_leave_works_without_the_hub(here, capsys):
    here.install()
    assert cli.main(["hub", "join", "h:3398", "c0de", "--no-name"]) == 0
    assert here.calls.read_text(encoding="utf-8").strip().endswith("computer - c0de")
    assert cli.main(["hub", "leave"]) == 0
    assert "hub remove 482913007" in capsys.readouterr().out
    assert left(rec.user_dir()) == ["hub-computer/line.key", "install.json"]


def test_uninstall_leaves_nothing_of_the_hub(here, capsys):
    here.install()
    assert cli.main(["hub", "join", "h", "c0de"]) == 0
    register = rec.user_dir() / "hub"
    register.mkdir()
    (register / "devices").write_text("x", encoding="utf-8")
    lock = hub._lock(register)
    with pytest.raises(hub.Stop, match="close it first"):
        hub.uninstall()
    hub.os.close(lock)
    assert hub.uninstall() == (0, True)
    assert left(rec.user_dir()) == ["install.json"] and not (linux.user_units() / hub.UNIT).exists()
    assert hub.uninstall() == (0, False)


def test_an_update_moves_the_helper_along(here, capsys):
    here.install()
    hub.follow("user-unit")
    assert here.asked == []  # not in a hub: nothing
    assert cli.main(["hub", "join", "h", "c0de"]) == 0
    record = rec.load(rec.user_dir())
    record.port = 3400
    record.save()
    hub.follow("user-unit")
    assert '"127.0.0.1" "3400"' in (linux.user_units() / hub.UNIT).read_text(encoding="utf-8")
    (linux.user_opt() / "bin" / hub.NAME).unlink()  # a rollback to a version from before the hub
    capsys.readouterr()
    hub.follow("user-unit")
    assert "has no session hub" in capsys.readouterr().out and \
        here.asked[-1] == f"systemctl --user disable --now {hub.UNIT}"  # nor tried again at each start


@pytest.fixture
def rolled_back(here, capsys):
    """In a hub, and the server here is one from before the hub."""
    here.install()
    assert cli.main(["hub", "join", "h", "c0de"]) == 0
    (linux.user_opt() / "bin" / hub.NAME).unlink()
    hub.follow("user-unit")
    capsys.readouterr()
    return here


def test_leave_after_a_rollback(rolled_back, capsys):
    assert cli.main(["hub", "leave"]) == 0
    out = capsys.readouterr().out
    assert "has no session hub" in out and "hub remove 482913007" in out and "Its helper is gone" in out
    assert left(rec.user_dir()) == ["hub-computer/line.key", "install.json"]
    assert not (linux.user_units() / hub.UNIT).exists()


def test_uninstall_after_a_rollback(rolled_back, capsys):
    assert hub.uninstall() == (0, True)
    assert "hub remove 482913007" in capsys.readouterr().out
    assert left(rec.user_dir()) == ["install.json"] and not (linux.user_units() / hub.UNIT).exists()


def test_name_after_a_rollback(rolled_back, capsys):
    assert cli.main(["hub", "name", "cellar"]) == 2
    out = capsys.readouterr().out
    assert "has no session hub" in out and "rdp-kit-server install" in out
    assert hub.joined("user")["label"] == "office (482 913 007)"


def test_doctor_says_what_is_wrong(here):
    here.install()
    assert cli.main(["hub", "join", "h", "c0de"]) == 0
    here.journal += "x This hub no longer knows this device. Ask whoever\nx the line has ended, a new one in 30 s\n"
    assert "no longer knows it" in hub.checks()[0].text
    here.journal = "x the hub knows this device\nx the line has ended, a new one in 2 s\n"
    assert "does not answer" in hub.checks()[0].text
    here.active = "failed"
    assert hub.checks()[0].fix == f"systemctl --user restart {hub.UNIT}"


def test_the_system_unit(here):
    text = hub.unit_text("system", {"hub": "fe80::1%eth0", "port": 3395}, ("127.0.0.1", 3388))
    assert "DynamicUser=yes" in text and "StateDirectory=rdp-kit-hub\n" in text and '"fe80::1%%eth0"' in text
    assert "WantedBy=multi-user.target" in text and "User=root" not in text


def test_a_port_that_was_opened_for_this_computer(here, capsys):
    here.install()
    for wrong in (["--port", "0"], ["--known-as", "192.0.2.7:40123"], ["--port", "3399", "--known-as", "192.0.2.7"],
                  ["--port", "3399", "--known-as", "home.example:40123"]):
        assert cli.main(["hub", "join", "hub.example", "c0de", *wrong]) == 2
    assert not here.calls.exists() and not hub._here()
    assert cli.main(["hub", "join", "hub.example", "c0de", "--port", "3391", "--known-as", "[2001:db8::7]:40123"]) == 0
    unit = (linux.user_units() / hub.UNIT).read_text(encoding="utf-8")
    assert f'"{hub.OURS}" "--port" "3391" "--known-as" "2001:db8::7" "40123" "computer"' in unit
    assert '"hub.example" "3395" "127.0.0.1" "3388"' in unit
    assert "straight to each other" in capsys.readouterr().out
    # it stays when the server moves to another port
    assert hub._open(hub._here()[1]) == ["--port", "3391", "--known-as", "2001:db8::7", "40123"]
