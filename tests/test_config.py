"""The config file: missing, incomplete, path with '~' (the cases of #1)."""
import os
import unittest
from unittest import mock

from ff_secrets_cli import config

from .support import CliTestCase


class MissingConfigTest(CliTestCase):
    def test_missing_config_names_the_file(self):
        path = self.tmp / "no-such-file.yaml"
        result = self.run_cli("read", "acme.api.credential", config_path=path)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(
            result.stderr,
            f"ff-secrets: config not found: {path} (it must set 'server-endpoint')\n",
        )

    def test_config_without_server_endpoint(self):
        path = self.write_config("# no endpoint here\nother-key: value\n")
        result = self.run_cli("read", "acme.api.credential", config_path=path)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "ff-secrets: missing 'server-endpoint' in config\n")

    def test_tilde_in_config_path_is_expanded_in_the_message(self):
        # HOME is the temporary directory, so '~' expands there.
        result = self.run_cli("read", "acme.api.credential", config_path="~/missing.yaml")
        self.assertEqual(result.returncode, 1)
        expanded = self.tmp / "missing.yaml"
        self.assertEqual(
            result.stderr,
            f"ff-secrets: config not found: {expanded} (it must set 'server-endpoint')\n",
        )
        self.assertNotIn("~", result.stderr)

    def test_run_without_env_needs_the_config(self):
        path = self.tmp / "no-such-file.yaml"
        result = self.run_cli("run", "--", "echo", "COMMAND-OUTPUT", config_path=path)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn(f"config not found: {path}", result.stderr)
        self.assertNotIn("COMMAND-OUTPUT", result.stderr)

    def test_inject_without_markers_needs_the_config(self):
        path = self.tmp / "no-such-file.yaml"
        result = self.run_cli("inject", config_path=path, stdin="TEXT-WITHOUT-MARKERS\n")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn(f"config not found: {path}", result.stderr)
        self.assertNotIn("TEXT-WITHOUT-MARKERS", result.stderr)


class ConfigModuleTest(CliTestCase):
    def test_tilde_in_config_path_finds_the_file(self):
        server = self.start_server()
        self.config_for(server)
        with mock.patch.dict(os.environ, {"HOME": str(self.tmp), "FF_SECRETS_CONFIG": "~/config.yaml"}):
            self.assertEqual(config.config_path(), self.tmp / "config.yaml")
            self.assertEqual(config.build_resolver().read("acme.api.credential"), "fake-acme-token")

    def test_config_path_is_read_at_each_call(self):
        first = self.write_config("server-endpoint: http://127.0.0.1:1\n", name="first.yaml")
        second = self.write_config("server-endpoint: http://127.0.0.1:2\n", name="second.yaml")
        with mock.patch.dict(os.environ, {"FF_SECRETS_CONFIG": str(first)}):
            self.assertEqual(config.config_path(), first)
        with mock.patch.dict(os.environ, {"FF_SECRETS_CONFIG": str(second)}):
            self.assertEqual(config.config_path(), second)

    def test_flat_yaml_ignores_comments_and_blank_lines(self):
        path = self.write_config(
            "# comment\n\nserver-endpoint: http://127.0.0.1:8666\nnot a pair\n  spaced-key :  spaced value  \n"
        )
        self.assertEqual(
            config._load_flat_yaml(path),
            {"server-endpoint": "http://127.0.0.1:8666", "spaced-key": "spaced value"},
        )


if __name__ == "__main__":
    unittest.main()
