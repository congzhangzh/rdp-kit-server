"""The server's TLS certificate and its key, shadow.crt and shadow.key in its own folder: are both there, and do
they belong together? The server doesn't start with a wrong pair (FreeRDP's shadow_cert_pair.c), so doctor says the
server's own sentence, and install and update look before they stop or copy anything. Read-only; never what is in
a file, and never a question for a password."""

from __future__ import annotations

import os
import ssl
import stat
import sys
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from rdp_kit_server.checks import FIX, Check
from rdp_kit_server.util import Stop

CRT, KEY = "shadow.crt", "shadow.key"

GOOD, NONE = "good", "none"  # belong together; neither is there: the server makes both at its next start
MISMATCH, NO_CRT, NO_KEY = "mismatch", "no-crt", "no-key"
CRT_CLOSED, KEY_CLOSED = "crt-closed", "key-closed"
CRT_INVALID, KEY_INVALID, KEY_PASSWORD = "crt-invalid", "key-invalid", "key-password"
UNSEEN = "unseen"  # this user may not look, or Python can't tell: nothing is claimed, the server says it itself
MISSING = (NO_CRT, NO_KEY)

_THEN_NEW = "; the next start then makes a new pair, and the apps ask about the new certificate."
# the server's own sentences, word for word (the product owner's words, row 7; FreeRDP's shadow_cert_pair_text)
SERVER = {
    MISMATCH: "The certificate {crt} and the key {key} don't belong together, so the server doesn't start: no app "
              "could connect securely. Put the right file back, or move both files away" + _THEN_NEW,
    NO_CRT: "The certificate {crt} is missing, but its key {key} is there, so the server doesn't start. Put the "
            "certificate back, or move the key away too" + _THEN_NEW,
    NO_KEY: "The key {key} is missing, but its certificate {crt} is there, so the server doesn't start. Put the key "
            "back, or move the certificate away too" + _THEN_NEW,
    CRT_CLOSED: "The certificate {crt} is there, but the server can't read it ({why}), so it doesn't start. Make the "
                "file readable for the user who runs the server, then start it again.",
    KEY_CLOSED: "The key {key} is there, but the server can't read it ({why}), so it doesn't start. Make the file "
                "readable for the user who runs the server, and for nobody else, then start it again.",
    CRT_INVALID: "There is no certificate the server can use in {crt}, so it doesn't start. Put the right file back, "
                 "or move it and the key {key} away" + _THEN_NEW,
    KEY_INVALID: "There is no key the server can use in {key}, so it doesn't start. Put the right file back, or move "
                 "it and the certificate {crt} away" + _THEN_NEW,
    KEY_PASSWORD: "The key {key} needs a password, which the server can't ask for, so it doesn't start. Put the same "
                  "key there without a password, readable only for the user who runs the server.",
}

_NOTHING = "Nothing was changed. "
_NEW = "so the new server would not start"
_OLD = "so the old server would lock every app out"
_GOES_ON = "Nothing was changed, and a server that is running goes on. "
_RESTART = "so the server would not start again"
_AGAIN = "then run the same command again"
_BOTH_AWAY = " With both moved away, the server makes a new pair, and the apps ask about the new certificate."
_BOTH_GONE = " With both gone, the server makes a new pair, and the apps ask about the new certificate."
# install, update and restart: said before anything changes; {so} is the new server's, this one's, or in a
# rollback the old one's
INSTALLER = {
    MISMATCH: "The certificate {crt} and the key {key} don't belong together, {so}. Put the right file back, or move "
              "both files away, " + _AGAIN + "." + _BOTH_AWAY,
    NO_CRT: "The certificate {crt} is missing, but its key {key} is there, {so}. Put the certificate back, or move "
            "the key away too, " + _AGAIN + "." + _BOTH_GONE,
    NO_KEY: "The key {key} is missing, but its certificate {crt} is there, {so}. Put the key back, or move the "
            "certificate away too, " + _AGAIN + "." + _BOTH_GONE,
    CRT_CLOSED: "The certificate {crt} is there, but the server can't read it ({why}), {so}. Make the file readable "
                "for the user who runs the server, " + _AGAIN + ".",
    KEY_CLOSED: "The key {key} is there, but the server can't read it ({why}), {so}. Make the file readable for the "
                "user who runs the server, and for nobody else, " + _AGAIN + ".",
    CRT_INVALID: "There is no certificate the server can use in {crt}, {so}. Put the right file back, or move both "
                 "files away, " + _AGAIN + "." + _BOTH_AWAY,
    KEY_INVALID: "There is no key the server can use in {key}, {so}. Put the right file back, or move both files "
                 "away, " + _AGAIN + "." + _BOTH_AWAY,
    KEY_PASSWORD: "The key {key} needs a password, which the server can't ask for, {so}. Put the same key there "
                  "without a password, readable only for the user who runs the server. Then run the same command "
                  "again.",
}
ROLLBACK_MISMATCH = ("the certificate {crt} and the key {key} don't belong together, so no app can connect securely. "
                     "Put the right file back, or move both files away and start the server again.")


@dataclass
class Pair:
    folder: Path
    code: str
    why: str = ""  # the system's own word, e.g. "Permission denied"

    @property
    def wrong(self) -> bool:
        """The server doesn't start with it."""
        return self.code in SERVER

    def text(self, words: str, so: str = "") -> str:
        return words.format(crt=self.folder / CRT, key=self.folder / KEY, why=self.why or "no reason given", so=so)


class _Password(Exception):
    """The key needs one: nobody is asked."""


def _no_password() -> str:
    raise _Password


def _see(path: Path) -> tuple[str, str]:
    """"" when path can be read, "missing", or "closed" with the system's own word."""
    try:
        path.lstat()
    except FileNotFoundError:
        return "missing", ""
    except OSError as e:
        return "closed", e.strerror or type(e).__name__
    try:
        # looked at before it is opened: a pipe would hold this program up
        if not stat.S_ISREG(path.stat().st_mode):
            return "closed", "not a file"
        with path.open("rb") as f:
            f.read(1)
    except OSError as e:
        return "closed", e.strerror or type(e).__name__
    return "", ""


def look(folder: Path, own: bool = True) -> Pair:
    """own: this program runs as the user the server runs as. For any other user a file that can't be read says
    nothing about the server, so it is UNSEEN then."""
    crt, key = folder / CRT, folder / KEY
    (see_crt, why_crt), (see_key, why_key) = _see(crt), _see(key)
    if "closed" in (see_crt, see_key) and not own:
        return Pair(folder, UNSEEN, why_crt or why_key)
    if see_crt == see_key == "missing":
        return Pair(folder, NONE)
    if "missing" in (see_crt, see_key):
        return Pair(folder, NO_CRT if see_crt else NO_KEY)
    if see_crt:
        return Pair(folder, CRT_CLOSED, why_crt)
    if see_key:
        return Pair(folder, KEY_CLOSED, why_key)
    return Pair(folder, _compare(crt, key))


def _compare(crt: Path, key: Path) -> str:
    # what the server does (FreeRDP takes the first certificate in the file): is there one at all?
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(
            cadata=crt.read_text(encoding="ascii", errors="replace"))
    except ValueError:  # an empty file (ssl.SSLError is an OSError, not a ValueError)
        return CRT_INVALID
    except ssl.SSLError:
        return CRT_INVALID
    except OSError:
        return UNSEEN
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with suppress(ssl.SSLError):  # a short key or an old signature is the owner's choice, not a wrong pair
        context.set_ciphers("ALL:@SECLEVEL=0")
    try:
        context.load_cert_chain(crt, key, password=_no_password)
    except _Password:
        return KEY_PASSWORD
    except ssl.SSLError as e:
        # another key of the same type; a key of another type (OpenSSL then has no certificate for it)
        if e.reason in ("KEY_VALUES_MISMATCH", "KEY_TYPE_MISMATCH", "NO_CERTIFICATE_ASSIGNED"):
            return MISMATCH
        # OpenSSL's plain "PEM lib": no key it can read. Anything else is not ours to judge: the server decides
        return KEY_INVALID if e.reason is None and "PEM lib" in str(e) else UNSEEN
    except (OSError, ValueError):
        return UNSEEN
    return GOOD


# --- the folder, and what each command does with it ----------------------------------------


def config_folder(home: Path) -> Path:
    """Linux and macOS: the shadow server's folder in the home of the user it runs as."""
    return home / ".config" / "freerdp" / "shadow"


def stop_install(folder: Path | None, own: bool = True) -> None:
    """install and update: a pair the new server would not start with stops them, before anything changes."""
    pair = look(folder, own) if folder else None
    if pair and pair.wrong:
        raise Stop(_NOTHING + pair.text(INSTALLER[pair.code], _NEW))


def stop_restart(folder: Path | None, own: bool = True) -> None:
    """restart: a server that runs has its pair in memory and lets apps in; stopped, it would not come back."""
    pair = look(folder, own) if folder else None
    if pair and pair.wrong:
        raise Stop(_GOES_ON + pair.text(INSTALLER[pair.code], _RESTART))


def before_rollback(folder: Path | None, own: bool = True) -> str:
    """rollback: a missing file stops it (an older server would write a new half that doesn't fit). Anything else is
    a warning, returned: a check of ours that is wrong must not take the way back away."""
    pair = look(folder, own) if folder else None
    if not pair or not pair.wrong:
        return ""
    if pair.code in MISSING:
        raise Stop(_NOTHING + pair.text(INSTALLER[pair.code], _OLD))
    return "Warning: " + pair.text(ROLLBACK_MISMATCH if pair.code == MISMATCH else SERVER[pair.code])


def doctor_checks(folder: Path | None, own: bool = True) -> list[Check]:
    """The server's own sentence when the pair is wrong; nothing otherwise."""
    pair = look(folder, own) if folder else None
    return [Check("certificate", FIX, pair.text(SERVER[pair.code]))] if pair and pair.wrong else []


def is_root() -> bool:
    return sys.platform != "win32" and os.geteuid() == 0
