"""Shared helpers for the tests: fake servers, temporary config files, the CLI as a subprocess.

The tests never reach a real server or a real secret: every config file they write
points at a server started by the test itself, on 127.0.0.1 and a free port.
"""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ENTRYPOINT = REPO_ROOT / "bin" / "ff-secrets"

# Fake secrets served by FakeServer. None of them is a real value.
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


class FakeServer:
    """A local stand-in for ff-secrets-server, serving SECRETS.

    Set `error` to (code, body) to make every request answer with that HTTP error.
    `requests` holds the paths of the requests received.
    """

    def __init__(self):
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.requests = []
        self._httpd.error = None
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )

    @property
    def endpoint(self):
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def requests(self):
        return self._httpd.requests

    @property
    def error(self):
        return self._httpd.error

    @error.setter
    def error(self, value):
        self._httpd.error = value

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join()


class SilentServer:
    """A server that accepts TCP connections and never answers."""

    def __init__(self):
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        # Connections complete in the backlog and are never read.
        self._sock.listen(8)

    @property
    def endpoint(self):
        host, port = self._sock.getsockname()[:2]
        return f"http://{host}:{port}"

    def stop(self):
        self._sock.close()


class CliTestCase(unittest.TestCase):
    """A test case with a temporary home directory and helpers to run the CLI."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def start_server(self):
        server = FakeServer().start()
        self.addCleanup(server.stop)
        return server

    def write_config(self, text, name="config.yaml"):
        path = self.tmp / name
        path.write_text(text)
        return path

    def config_for(self, server):
        return self.write_config(f"server-endpoint: {server.endpoint}\n")

    def cli_env(self, config_path):
        """Environment for the CLI: a temporary HOME, and FF_SECRETS_CONFIG always set."""
        env = dict(os.environ)
        env["HOME"] = str(self.tmp)
        env["FF_SECRETS_CONFIG"] = str(config_path)
        return env

    def run_cli(self, *args, config_path, stdin="", timeout=30):
        """Run bin/ff-secrets as a subprocess and return the CompletedProcess."""
        return subprocess.run(
            [sys.executable, str(ENTRYPOINT), *args],
            input=stdin,
            capture_output=True,
            text=True,
            cwd=self.tmp,
            env=self.cli_env(config_path),
            timeout=timeout,
        )
