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

    def wheel(self, version: str, changed: dict[str, str] | None = None) -> bytes:
        """This source as version; it asks this server where it would ask GitHub and PyPI."""
        path = self.folder / "wheel.zip"
        info, files = f"{updates.MODULE}-{version}.dist-info", {}
        for source in sorted(SOURCE.rglob("*")):
            name = source.relative_to(SOURCE).as_posix()
            if source.is_file() and "__pycache__" not in name and not name.startswith(("client/", "server/")):
                files[f"{updates.MODULE}/{name}"] = source.read_bytes()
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
        files |= {f"{info}/{name}": text.encode("utf-8") for name, text in {
            "METADATA": f"Metadata-Version: 2.1\nName: {updates.NAME}\nVersion: {version}\n",
            "WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            "entry_points.txt": f"[console_scripts]\n{updates.NAME} = {updates.MODULE}.{entry}:main\n"}.items()}
        digest = {name: base64.urlsafe_b64encode(hashlib.sha256(data).digest()) for name, data in files.items()}
        record = "".join(f"{name},sha256={digest[name].decode().rstrip('=')},{len(data)}\n"
                         for name, data in files.items()) + f"{info}/RECORD,,\n"
        with zipfile.ZipFile(path, "w") as out:
            for name, data in (files | {f"{info}/RECORD": record.encode("utf-8")}).items():
                out.writestr(name, data)
        return path.read_bytes()

    def publish(self, version: str, changed=None, *, github=None, pypi=None, served=None, publisher=None,
                subject=None, body="- Better."):
        """A release everywhere; each keyword makes one place lie."""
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
                {"publisher": by, "attestations": [{"envelope": {"statement": base64.b64encode(
                    json.dumps(statement).encode("utf-8")).decode()}}]}]}}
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
        return [r for r in self.server.requests if r.startswith("/files/") and r.endswith(".whl")]


@pytest.fixture
def index(fake, tmp_path):  # noqa: F811
    if not UV or os.name == "nt":
        pytest.skip("the real uv, on Linux or a Mac")
    fake.requests.clear()
    return Index(fake, tmp_path)
