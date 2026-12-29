"""Our releases on 127.0.0.1 for the real uv: this package's own source as wheels of any version,
the list of releases, PyPI's index and its provenance. uv works in folders of the test only."""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fake_releases import fake  # noqa: F401  (a fixture)

import rdp_kit_server as package
from rdp_kit_server import updates

SOURCE = Path(package.__file__).parent
UV = shutil.which("uv")

# In the place of pypi-attestations and what it needs: the same names, and a "signature" that is only words.
# How the check goes wrong is in the attestation too ("way").
CHECKER = {"platformdirs.py": "", "sigstore/__init__.py": "", "sigstore/errors.py": "class TUFError(Exception): pass\n",
           "pypi_attestations/__init__.py": '''
import os, sys, time
from types import SimpleNamespace as Some
from sigstore.errors import TUFError

class AttestationError(ValueError): pass

def Distribution(name, digest): return Some(name=name, digest=digest)
def GitHubPublisher(repository, workflow): return Some(repository=repository, workflow=workflow)

class Attestation:
    def __init__(self, given): self.given = given
    def verify(self, signer, file):
        way = self.given.get("way")
        if way == "no list of keys": raise TUFError("no route")
        if way == "no list, no words": raise TUFError() from TimeoutError()
        if way == "crash": raise RuntimeError("something broke")
        if way == "ends": os._exit(0)
        if way == "slow": time.sleep(60)
        if way == "other words": print("all is well"); sys.stdout.flush(); os._exit(0)
        if way == "yes, and a fault": print("signed", file.digest); sys.stdout.flush(); os._exit(3)
        if self.given["signed"] != [file.name, file.digest, signer.repository, signer.workflow]:
            raise AttestationError("Verification failed: not this signer or not this file")

class Provenance:
    @staticmethod
    def model_validate(given):
        return Some(attestation_bundles=[Some(attestations=[Attestation(a) for a in b["attestations"]])
                                         for b in given["attestation_bundles"]])
'''}
CHECKER_FILE = "pypi_attestations-1.0-py3-none-any.whl"


def pack(path: Path, name: str, version: str, files: dict[str, bytes], entry: str = "") -> bytes:
    """A wheel with these files."""
    info = f"{name}-{version}.dist-info"
    files = files | {f"{info}/{n}": text.encode("utf-8") for n, text in {
        "METADATA": f"Metadata-Version: 2.1\nName: {name.replace('_', '-')}\nVersion: {version}\n",
        "WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        **({"entry_points.txt": entry} if entry else {})}.items()}
    digest = {n: base64.urlsafe_b64encode(hashlib.sha256(data).digest()) for n, data in files.items()}
    record = "".join(f"{n},sha256={digest[n].decode().rstrip('=')},{len(data)}\n"
                     for n, data in files.items()) + f"{info}/RECORD,,\n"
    with zipfile.ZipFile(path, "w") as out:
        for n, data in (files | {f"{info}/RECORD": record.encode("utf-8")}).items():
            out.writestr(n, data)
    return path.read_bytes()


class Index:
    def __init__(self, server, folder: Path):
        self.server, self.folder, self.releases, self.files = server, folder, [], []
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("UV_", "VIRTUAL_ENV", "PYTHONPATH"))}
        self.env |= {"HOME": str(folder), "USERPROFILE": str(folder),
                     "UV_DEFAULT_INDEX": f"{server.base}/simple",
                     "UV_CACHE_DIR": str(folder / "cache"), "UV_TOOL_DIR": str(folder / "tools"),
                     "UV_TOOL_BIN_DIR": str(folder / "bin"), "UV_NO_CONFIG": "1", "UV_PYTHON": sys.executable,
                     "UV_HTTP_RETRIES": "0", "SSL_CERT_FILE": str(server.cert),
                     "XDG_STATE_HOME": str(folder / "state"),
                     "XDG_CONFIG_HOME": str(folder / "config"), "UV": UV or "", "PYTHONUTF8": "1"}
        self.pins = self.checker(CHECKER)

    def wheel(self, version: str, changed: dict[str, str] | None = None) -> bytes:
        """This source as version; it asks this server where it would ask GitHub and PyPI."""
        path = self.folder / "wheel.zip"
        files = {}
        for source in sorted(SOURCE.rglob("*")):
            name = source.relative_to(SOURCE).as_posix()
            if source.is_file() and "__pycache__" not in name and not name.startswith(("client/", "server/")):
                files[f"{updates.MODULE}/{name}"] = source.read_bytes()
        files[f"{updates.MODULE}/signature_check.txt"] = self.pins.encode("utf-8")
        ours = files[f"{updates.MODULE}/updates.py"].decode("utf-8")
        ours = re.sub(r"https://(api\.github\.com/repos|pypi\.org)/", f"{self.server.base}/", ours)
        files[f"{updates.MODULE}/updates.py"] = ours.encode("utf-8")
        # a server may really be installed on this computer: its record is never read or written from here
        record, real = files[f"{updates.MODULE}/record.py"].decode("utf-8"), 'Path("/var/lib/rdp-kit-server")'
        assert record.count(real) == 1
        ours = record.replace(real, f"Path({str(self.folder / 'system')!r})")
        files[f"{updates.MODULE}/record.py"] = ours.encode("utf-8")
        files |= {f"{updates.MODULE}/{name}": text.encode("utf-8") for name, text in (changed or {}).items()}
        entry = "start" if updates.NAME.endswith("client") else "cli"
        return pack(path, updates.MODULE, version, files,
                    f"[console_scripts]\n{updates.NAME} = {updates.MODULE}.{entry}:main\n")

    def checker(self, files: dict[str, str]) -> str:
        """What checks signatures, as a wheel on this server; the text of the list that names it."""
        data = pack(self.folder / "checker.zip", "pypi_attestations", "1.0",
                    {name: text.encode("utf-8") for name, text in files.items()})
        self.server.answers |= {f"/files/{CHECKER_FILE}": data, "/simple/pypi-attestations/": {
            "meta": {"api-version": "1.1"}, "name": "pypi-attestations", "versions": ["1.0"], "files": [
                {"filename": CHECKER_FILE, "url": f"{self.server.base}/files/{CHECKER_FILE}",
                 "hashes": {"sha256": hashlib.sha256(data).hexdigest()}}]}}
        return f"pypi-attestations==1.0 --hash=sha256:{hashlib.sha256(data).hexdigest()}\n"

    def publish(self, version: str, changed=None, *, github=None, pypi=None, served=None, publisher=None,
                subject=None, signer=(f"{updates.OWNER}/{updates.NAME}", updates.WORKFLOW), way="",
                body="- Better."):
        """A release everywhere; each keyword makes one place lie. signer: who really signed it;
        way: how the check itself goes wrong."""
        data = self.wheel(version, changed)
        name, sha = f"{updates.MODULE}-{version}-py3-none-any.whl", hashlib.sha256(data).hexdigest()
        self.releases.insert(0, {"tag_name": version, "body": body, "assets": [
            {"name": name, "digest": f"sha256:{github or sha}"}]})
        self.files.append({"filename": name, "url": f"{self.server.base}/files/{name}", "core-metadata": True,
                           "hashes": {"sha256": pypi or sha}, "yanked": False, "requires-python": ">=3.10"})
        statement = {"subject": [{"name": name, "digest": {"sha256": subject or sha}}]}
        by = {"kind": "GitHub", "repository": f"{updates.OWNER}/{updates.NAME}", "workflow": updates.WORKFLOW,
              "environment": None} | (publisher or {})
        self.server.answers |= {
            f"/{updates.OWNER}/{updates.NAME}/releases?per_page=30": self.releases,
            f"/simple/{updates.NAME}/": {"meta": {"api-version": "1.1"}, "name": updates.NAME, "files": self.files,
                                         "versions": [r["tag_name"] for r in self.releases]},
            f"/files/{name}": data if served is None else self.wheel(version, served),
            f"/files/{name}.metadata":
                f"Metadata-Version: 2.1\nName: {updates.NAME}\nVersion: {version}\n".encode("utf-8"),
            f"/integrity/{updates.NAME}/{version}/{name}/provenance": {"attestation_bundles": [
                {"publisher": by, "attestations": [{"way": way, "signed": [name, sha, *signer], "envelope": {
                    "statement": base64.b64encode(json.dumps(statement).encode("utf-8")).decode()}}]}]}}
        return name

    def uv(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([UV, *args], env=self.env, capture_output=True, encoding="utf-8", timeout=120)

    def run(self, *args) -> subprocess.CompletedProcess:
        """The installed program, as a person starts it."""
        return subprocess.run([str(self.folder / "bin" / updates.NAME), *args], env=self.env, capture_output=True,
                              encoding="utf-8", timeout=180)

    def install(self, version: str) -> None:
        done = self.uv("tool", "install", f"{updates.NAME}=={version}")
        assert done.returncode == 0, done.stderr

    def version(self) -> str:
        return self.run("--version").stdout.split()[-1]

    def downloads(self) -> list[str]:
        return [r for r in self.server.requests if r.startswith(f"/files/{updates.MODULE}-") and r.endswith(".whl")]


@pytest.fixture
def index(fake, tmp_path):  # noqa: F811
    if not UV or os.name == "nt":
        pytest.skip("the real uv, on Linux or a Mac")
    fake.requests.clear()
    return Index(fake, tmp_path)
