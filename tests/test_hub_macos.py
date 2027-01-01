"""`rdp-kit-server hub join` on macOS: the daemons, the account, the addresses, and what is left after leave and
uninstall. dscl, launchctl, ifconfig and ps are stand-ins that keep what they were told; the program is test_hub.py's."""

from __future__ import annotations

import plistlib
import subprocess
import sys

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("the stand-in for the program is a shell script", allow_module_level=True)

from test_hub import PROGRAM

from rdp_kit_server import bundle, cli, hub, hub_macos
from rdp_kit_server import record as rec


# as the real one: a key is two files, and one without the other is none (a GitHub Mac showed it, run 53076406671)
MAC_PROGRAM = PROGRAM.replace('    echo k > "$2/line.key"; printf', """\
    [ -e "$2/line.key" ] && [ ! -e "$2/line.crt" ] && { echo "$2: no key could be made there" >&2; exit 1; }
    echo k > "$2/line.key"; echo c > "$2/line.crt"; printf""")
assert MAC_PROGRAM != PROGRAM


class Mac:
    """The parts of a Mac that join touches."""

    def __init__(self, root):
        self.root = root
        self.people = {"/Users/nobody": {"UniqueID": "-2"}, "/Users/_other": {"UniqueID": "450"},
                       "/Groups/_someone": {"PrimaryGroupID": "451"}}
        self.addresses = ["127.0.0.1"]
        self.loaded = {}
        self.given = []
        self.made = 0

    def run(self, cmd, check=True, quiet=False):
        code, out = getattr(self, cmd[0])(*cmd[1:])
        if code and check:
            raise hub.Stop(f"{cmd[0]} failed")
        return subprocess.CompletedProcess(cmd, code, out, "")

    def dscl(self, where, what, path, key="", value=""):
        if what == "-list":
            return 0, "".join(f"{p.rsplit('/', 1)[1]:<20} {k[key]}\n" for p, k in self.people.items()
                              if p.startswith(path) and key in k)
        if what == "-create":
            self.made += path not in self.people
            self.people.setdefault(path, {"GeneratedUID": f"U-{self.made}"})
            self.people[path] |= {key: value} if key else {}
            return 0, ""
        if path not in self.people:
            return 56, "<dscl_cmd> DS Error: -14136 (eDSRecordNotFound)\n"
        if what == "-delete":
            del self.people[path]
            return 0, ""
        return 0, f"{key}: {self.people[path][key]}\n" if key in self.people[path] else f"No such key: {key}\n"

    def ifconfig(self, device, what="", address="", *more):
        assert device == "lo0"
        if what == "-alias":
            self.addresses.remove(address)
        return 0, "lo0: flags=8049<UP> mtu 16384\n" + "".join(f"\tinet {a} netmask 0xff000000\n" for a in self.addresses)

    def launchctl(self, what, target, path=""):
        if what == "bootstrap":
            plist = plistlib.loads(open(path, "rb").read())
            self.loaded[plist["Label"]] = plist
            if plist["ProgramArguments"][0] == "/bin/sh":
                self.addresses += [w for w in plist["ProgramArguments"][2].split()
                                   if w.startswith("127.77.") and w not in self.addresses]
            return 0, ""
        label = target.removeprefix("system/")
        if label not in self.loaded:
            return 113, ""
        if what == "bootout":
            del self.loaded[label]
        return 0, ""

    def ps(self, *args):
        helper = self.loaded.get(hub_macos.LABEL)
        return 0, "    1 /sbin/launchd\n" + (f"  812 {' '.join(helper['ProgramArguments'])}\n" if helper else "")


@pytest.fixture
def mac(monkeypatch, tmp_path):
    box = Mac(tmp_path)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(rec, "system_dir", lambda: hub._base("system"))  # conftest.py's, never a real one
    monkeypatch.setattr(bundle, "SERVER", tmp_path / "bundle")
    monkeypatch.setattr(hub, "_keeper", lambda: hub_macos)
    monkeypatch.setattr(hub, "is_admin", lambda: True)
    monkeypatch.setattr(hub_macos, "run", box.run)
    monkeypatch.setattr(hub_macos, "DAEMONS", tmp_path / "daemons")
    monkeypatch.setattr(hub_macos, "installed", lambda: tmp_path / "app" / hub_macos.PROGRAM)
    monkeypatch.setattr(hub_macos, "caller", lambda: {})
    monkeypatch.setattr(hub_macos.os, "chown", lambda path, uid, gid, follow_symlinks: box.given.append((path.name, uid)))
    (tmp_path / "daemons").mkdir()
    for program in (hub_macos.bundled(), hub_macos.installed()):
        program.parent.mkdir(parents=True)
        program.write_text(MAC_PROGRAM, encoding="utf-8")
        program.chmod(0o755)
    rec.new(rec.system_dir(), mode="daemon", port=3388, server_version="1", kit_release="k").save()
    return box


def left(mac):
    return sorted(p.name for p in hub_macos.top().rglob("*") if p.is_file()), sorted(mac.loaded), mac.addresses, \
        [p for p in mac.people if hub_macos.ACCOUNT in p], list((mac.root / "daemons").iterdir())


def test_join(mac, capsys):
    assert cli.main(["hub", "join", "hub.example", "c0de", "--name", "office"]) == 0
    user = mac.people["/Users/_rdpkithub"]
    assert user["UniqueID"] == user["PrimaryGroupID"] == mac.people["/Groups/_rdpkithub"]["PrimaryGroupID"] == "452"
    assert (user["IsHidden"], user["UserShell"], user["NFSHomeDirectory"]) == ("1", "/usr/bin/false", "/var/empty")
    helper = mac.loaded[hub_macos.LABEL]
    assert helper["UserName"] == "_rdpkithub" and helper["KeepAlive"] and helper["RunAtLoad"]
    assert helper["ProgramArguments"][-6:] == ["computer", str(hub_macos.folder()), "hub.example", "3395",
                                               "127.0.0.1", "3388"]
    assert mac.addresses == ["127.0.0.1", *hub_macos.ADDRESSES]
    assert "UserName" not in mac.loaded[hub_macos.ADDRESSES_LABEL]  # root adds the addresses, and only that
    assert mac.given == [("data", 452), ("log.txt", 452)]
    log = helper["StandardOutPath"]
    assert log == helper["StandardErrorPath"] == str(hub_macos.folder().parent / "log.txt")  # not in the helper's folder
    assert hub_macos._log().stat().st_mode & 0o777 == 0o600
    assert hub_macos.folder().stat().st_mode & 0o777 == 0o700
    assert hub.joined("system")["label"] == "office (482 913 007)"
    assert [c.status for c in hub.checks()] == ["ok"]
    del mac.loaded[hub_macos.LABEL]
    assert hub.checks()[0].status == "fix" and "launchctl" in hub.checks()[0].fix


def test_leave_keeps_the_key_and_uninstall_nothing(mac):
    mac.addresses.append("127.77.0.3")  # somebody else's, from before
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    assert sorted(mac.addresses) == ["127.0.0.1", *hub_macos.ADDRESSES]
    assert cli.main(["hub", "leave"]) == 0
    assert left(mac) == (["line.crt", "line.key"], [], ["127.0.0.1", "127.77.0.3"], [], [])
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    assert mac.given[-4:] == [("data", 452), ("line.key", 452), ("line.crt", 452), ("log.txt", 452)]
    assert hub.uninstall() == (0, True)
    assert not hub_macos.top().exists() and left(mac)[1:] == ([], ["127.0.0.1", "127.77.0.3"], [], [])
    assert hub.uninstall() == (0, False)


def test_a_hub_that_says_no_leaves_nothing(mac):
    assert cli.main(["hub", "join", "hub.example:3399", "c0de"]) == 1
    assert not hub_macos.top().exists() and left(mac)[1:] == ([], ["127.0.0.1"], [], [])
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    assert cli.main(["hub", "leave"]) == 0
    assert cli.main(["hub", "join", "hub.example:3399", "c0de"]) == 1
    assert left(mac) == (["line.crt", "line.key"], [], ["127.0.0.1"], [], [])


@pytest.mark.parametrize("what", ["/Users/_rdpkithub", "/Groups/_rdpkithub"])
def test_somebody_elses_account_stays(mac, capsys, what):
    mac.people[what] = {"GeneratedUID": "theirs", "UniqueID": "460", "PrimaryGroupID": "460"}
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 2
    assert "didn't make it" in capsys.readouterr().out
    hub_macos.remove()
    assert mac.people[what]["GeneratedUID"] == "theirs" and not hub_macos.top().exists()


def test_a_key_that_points_elsewhere_is_not_kept(mac):
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    other = mac.root / "other"
    other.write_text("somebody's", encoding="utf-8")
    (hub_macos.folder() / "line.key").unlink()
    (hub_macos.folder() / "line.key").symlink_to(other)
    assert cli.main(["hub", "leave"]) == 0
    assert left(mac)[0] == [] and other.read_text(encoding="utf-8") == "somebody's"


def test_an_update_restarts_it_and_a_version_without_a_hub_stops_it(mac):
    assert cli.main(["hub", "join", "hub.example", "c0de"]) == 0
    made = hub_macos._made()
    hub.follow("daemon")
    assert hub_macos.LABEL in mac.loaded and hub_macos._made() == made
    assert mac.addresses == ["127.0.0.1", *hub_macos.ADDRESSES]
    hub_macos.installed().rename(mac.root / "away")
    hub.follow("daemon")
    assert hub_macos.LABEL not in mac.loaded
    (mac.root / "away").rename(hub_macos.installed())
    hub.follow("daemon")
    assert hub_macos.LABEL in mac.loaded
