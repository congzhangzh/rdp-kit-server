"""A release list of our own on 127.0.0.1, over https, that counts every request it gets."""

import http.server
import json
import shutil
import ssl
import subprocess
import threading

import pytest

HAVE, NEW = "20261229.2", "20261229.10"  # .10 is newer than .2: numbers, not text


def release(name, version, body="- Something is better.\n- Something else.", digest="0" * 64, **more):
    """As GitHub gives one, with a file for every system."""
    files = [f"{name.replace('-', '_')}-{version}-py3-none-{tag}.whl" for tag in (
        "any", "manylinux_2_17_x86_64", "manylinux_2_17_aarch64", "macosx_11_0_arm64", "macosx_11_0_x86_64",
        "win_amd64", "win_arm64")]
    return {"tag_name": version, "draft": False, "prerelease": False, "body": body,
            "assets": [{"name": f, "digest": f"sha256:{digest}"} for f in files]} | more


class FakeReleases:
    def __init__(self, folder):
        self.requests, self.headers = [], []
        self.answers = {}  # path -> something for JSON, bytes, or an int: that status
        self.cut = 0  # bytes of the promised length that never come
        cert, private = folder / "cert.pem", folder / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj",
                        "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(private),
                        "-out", str(cert)], check=True, capture_output=True)
        self.cert = cert
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fake.requests.append(self.path)
                fake.headers.append(dict(self.headers))
                answer = fake.answers.get(self.path, 404)
                if isinstance(answer, int):
                    self.send_response(answer)
                    self.send_header("Location", "https://localhost/elsewhere")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                data = answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Length", str(len(data) + fake.cut))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, private)
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True,
                                                 do_handshake_on_connect=False)
        # by number: Windows tries localhost over IPv6 first, 2 s for each request
        self.base = f"https://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake(tmp_path_factory, monkeypatch):
    from rdp_kit_server import updates
    if not shutil.which("openssl"):
        pytest.skip("no openssl for the test's certificate")
    server = FakeReleases(tmp_path_factory.mktemp("releases"))
    monkeypatch.setenv("SSL_CERT_FILE", str(server.cert))
    for proxy in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(proxy, raising=False)
    monkeypatch.setattr(updates, "RELEASES", f"{server.base}/releases")
    server.answers["/releases"] = [release(updates.NAME, NEW), release(updates.NAME, HAVE)]
    yield server
    server.close()
