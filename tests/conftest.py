"""Shared fixtures for the tests: fake servers, temporary config files, the CLI.

The tests never reach a real server or a real secret: every config file they write
points at a server started by the test itself, on 127.0.0.1 and a free port, and
HOME is always a temporary directory.
"""
import io
import os
import socket
import subprocess
import sys
import threading
import urllib.parse
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from ff_secrets_cli import cli

REPO_ROOT = Path(__file__).resolve().parent.parent
ENTRYPOINT = REPO_ROOT / "bin" / "ff-secrets"

# Fake secrets served by the fake server. None of them is a real value.
SECRETS = {
    "acme.api.credential": "fake-acme-token",
    "acme.db.password": "fake-db-password",
    "other.service.key": "fake-other-key",
}


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        server = self.server
        server.requests.append(self.path)
        if server.error is not None:
            code, body = server.error
            self._reply(code, body)
            return
        url = urllib.parse.urlsplit(self.path)
        if url.path.startswith("/v1/secret/"):
            alias = urllib.parse.unquote(url.path[len("/v1/secret/"):])
            if alias in SECRETS:
                self._reply(200, SECRETS[alias])
            else:
                self._reply(404, f"unknown alias: {alias}")
        elif url.path == "/v1/aliases":
            prefix = urllib.parse.parse_qs(url.query).get("prefix", [""])[0]
            names = sorted(a for a in SECRETS if a.startswith(prefix))
            self._reply(200, "\n".join(names))
        else:
            self._reply(404, "not found")

    def _reply(self, code, body):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        pass


def _endpoint(address):
    host, port = address[:2]
    return f"http://{host}:{port}"


@pytest.fixture
def tmp_home(tmp_path, monkeypatch):
    """A temporary directory used as HOME, so that '~' never points at the real one."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def server():
    """A local stand-in for ff-secrets-server, serving SECRETS.

    Set `server.error` to (code, body) to make every request answer with that HTTP
    error. `server.requests` holds the paths of the requests received, and
    `server.endpoint` its URL.
    """
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.requests = []
    httpd.error = None
    httpd.endpoint = _endpoint(httpd.server_address)
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()
    thread.join()


@pytest.fixture
def silent_endpoint():
    """The URL of a server that accepts TCP connections and never answers."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    # Connections complete in the backlog and are never read.
    sock.listen(8)
    yield _endpoint(sock.getsockname())
    sock.close()


@pytest.fixture
def write_config(tmp_home):
    """Write a config file in the temporary HOME and return its path."""

    def write(text, name="config.yaml"):
        path = tmp_home / name
        path.write_text(text)
        return path

    return write


@pytest.fixture
def server_config(server, write_config):
    """The path of a config file pointing at the fake server."""
    return write_config(f"server-endpoint: {server.endpoint}\n")


@pytest.fixture
def run_cli(tmp_home):
    """Run bin/ff-secrets as a subprocess and return the CompletedProcess.

    The CLI gets the temporary HOME, and FF_SECRETS_CONFIG is always set.
    """

    def run(*args, config_path, stdin="", timeout=30):
        env = {**os.environ, "HOME": str(tmp_home), "FF_SECRETS_CONFIG": str(config_path)}
        return subprocess.run(
            [sys.executable, str(ENTRYPOINT), *args],
            input=stdin,
            capture_output=True,
            text=True,
            cwd=tmp_home,
            env=env,
            timeout=timeout,
        )

    return run


@pytest.fixture
def call(server_config, monkeypatch):
    """Call a command function in process, with the config of the fake server.

    Returns what the command printed on stdout.
    """
    monkeypatch.setenv("FF_SECRETS_CONFIG", str(server_config))

    def invoke(*argv, stdin=""):
        args = cli.build_parser().parse_args(list(argv))
        out = io.StringIO()
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        with redirect_stdout(out):
            args.func(args)
        return out.getvalue()

    return invoke
