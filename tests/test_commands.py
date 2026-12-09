"""The commands read, list, run and inject against a local fake server."""
import io
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

from ff_secrets_cli import cli, client
from ff_secrets_cli.errors import FfSecretsError

from .support import CliTestCase, SilentServer


class InProcessTestCase(CliTestCase):
    """Calls the command functions directly, with the config of a fake server."""

    def setUp(self):
        super().setUp()
        self.server = self.start_server()
        patcher = mock.patch.dict(os.environ, {"FF_SECRETS_CONFIG": str(self.config_for(self.server))})
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, *argv, stdin=""):
        args = cli.build_parser().parse_args(list(argv))
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(sys, "stdin", io.StringIO(stdin)):
            args.func(args)
        return out.getvalue()


class ReadTest(InProcessTestCase):
    def test_read_prints_the_value_without_newline(self):
        self.assertEqual(self.call("read", "acme.api.credential"), "fake-acme-token")
        self.assertEqual(self.server.requests, ["/v1/secret/acme.api.credential"])

    def test_read_with_newline_flag(self):
        self.assertEqual(self.call("read", "-n", "acme.api.credential"), "fake-acme-token\n")

    def test_read_unknown_alias_raises_the_server_message(self):
        with self.assertRaises(FfSecretsError) as ctx:
            self.call("read", "no.such.alias")
        self.assertEqual(str(ctx.exception), "unknown alias: no.such.alias")


class ListTest(InProcessTestCase):
    def test_list_all_aliases(self):
        self.assertEqual(
            self.call("list"),
            "acme.api.credential\nacme.db.password\nother.service.key\n",
        )
        self.assertEqual(self.server.requests, ["/v1/aliases"])

    def test_list_by_prefix(self):
        self.assertEqual(self.call("list", "acme."), "acme.api.credential\nacme.db.password\n")
        self.assertEqual(self.server.requests, ["/v1/aliases?prefix=acme."])


class InjectTest(InProcessTestCase):
    def test_inject_from_stdin_to_stdout(self):
        template = "token = ffsec:acme.api.credential\nplain = unchanged\npw: ffsec:acme.db.password\n"
        self.assertEqual(
            self.call("inject", stdin=template),
            "token = fake-acme-token\nplain = unchanged\npw: fake-db-password\n",
        )

    def test_inject_from_file_to_file(self):
        source = self.tmp / "config.tmpl"
        target = self.tmp / "config.out"
        source.write_text("api-token: ffsec:other.service.key\n")
        self.assertEqual(self.call("inject", "-i", str(source), "-o", str(target)), "")
        self.assertEqual(target.read_text(), "api-token: fake-other-key\n")

    def test_inject_without_markers_leaves_the_text_unchanged(self):
        self.assertEqual(self.call("inject", stdin="no markers here\n"), "no markers here\n")
        self.assertEqual(self.server.requests, [])


class RunTest(CliTestCase):
    """run replaces the process with the command, so it is tried as a subprocess."""

    PRINT_ENV = "import os; print(os.environ.get('API_TOKEN')); print(os.environ.get('DB_PASSWORD'))"

    def test_run_with_env(self):
        server = self.start_server()
        result = self.run_cli(
            "run",
            "--env", "API_TOKEN=acme.api.credential",
            "--env", "DB_PASSWORD=acme.db.password",
            "--", sys.executable, "-c", self.PRINT_ENV,
            config_path=self.config_for(server),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "fake-acme-token\nfake-db-password\n")

    def test_run_with_env_file(self):
        server = self.start_server()
        env_file = self.tmp / "vars.env"
        env_file.write_text("# secrets for the command\n\nAPI_TOKEN=acme.api.credential\n DB_PASSWORD = acme.db.password \n")
        result = self.run_cli(
            "run", "--env-file", str(env_file),
            "--", sys.executable, "-c", self.PRINT_ENV,
            config_path=self.config_for(server),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "fake-acme-token\nfake-db-password\n")

    def test_run_passes_the_exit_code_of_the_command(self):
        server = self.start_server()
        result = self.run_cli(
            "run", "--", sys.executable, "-c", "import sys; sys.exit(7)",
            config_path=self.config_for(server),
        )
        self.assertEqual(result.returncode, 7)

    def test_run_with_malformed_env(self):
        server = self.start_server()
        result = self.run_cli(
            "run", "--env", "API_TOKEN", "--", "echo", "COMMAND-OUTPUT",
            config_path=self.config_for(server),
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ff-secrets: malformed --env (expected VAR=alias): API_TOKEN\n")

    def test_run_with_unknown_alias_does_not_start_the_command(self):
        server = self.start_server()
        result = self.run_cli(
            "run", "--env", "API_TOKEN=no.such.alias", "--", "echo", "COMMAND-OUTPUT",
            config_path=self.config_for(server),
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ff-secrets: unknown alias: no.such.alias\n")


class ServerErrorTest(CliTestCase):
    def test_http_error_with_body_shows_the_body(self):
        server = self.start_server()
        server.error = (403, "access denied for this alias")
        result = self.run_cli("read", "acme.api.credential", config_path=self.config_for(server))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ff-secrets: access denied for this alias\n")

    def test_http_error_without_body_shows_the_code(self):
        server = self.start_server()
        server.error = (500, "")
        result = self.run_cli("list", config_path=self.config_for(server))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ff-secrets: server returned HTTP 500\n")

    def test_inject_with_http_error_prints_nothing_of_the_text(self):
        server = self.start_server()
        server.error = (500, "")
        result = self.run_cli(
            "inject", stdin="token = ffsec:acme.api.credential\n", config_path=self.config_for(server)
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ff-secrets: server returned HTTP 500\n")


class TimeoutTest(CliTestCase):
    def test_server_that_does_not_answer_times_out_after_5_seconds(self):
        self.assertEqual(client.TIMEOUT_SECONDS, 5)
        silent = SilentServer()
        self.addCleanup(silent.stop)
        path = self.write_config(f"server-endpoint: {silent.endpoint}\n")
        start = time.monotonic()
        result = self.run_cli("read", "acme.api.credential", config_path=path, timeout=20)
        elapsed = time.monotonic() - start
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, f"ff-secrets: cannot reach server at {silent.endpoint}: timed out\n")
        self.assertGreaterEqual(elapsed, 4.5)
        self.assertLess(elapsed, 10)


if __name__ == "__main__":
    unittest.main()
