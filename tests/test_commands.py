"""The commands read, list, run and inject against a local fake server."""
import sys
import time

import pytest

from ff_secrets_cli import client
from ff_secrets_cli.errors import FfSecretsError


# read, list and inject: the command functions, called in process.

def test_read_prints_the_value_without_newline(call, server):
    assert call("read", "acme.api.credential") == "fake-acme-token"
    assert server.requests == ["/v1/secret/acme.api.credential"]


def test_read_with_newline_flag(call):
    assert call("read", "-n", "acme.api.credential") == "fake-acme-token\n"


def test_read_unknown_alias_raises_the_server_message(call):
    with pytest.raises(FfSecretsError) as excinfo:
        call("read", "no.such.alias")
    assert str(excinfo.value) == "unknown alias: no.such.alias"


def test_list_all_aliases(call, server):
    assert call("list") == "acme.api.credential\nacme.db.password\nother.service.key\n"
    assert server.requests == ["/v1/aliases"]


def test_list_by_prefix(call, server):
    assert call("list", "acme.") == "acme.api.credential\nacme.db.password\n"
    assert server.requests == ["/v1/aliases?prefix=acme."]


def test_inject_from_stdin_to_stdout(call):
    template = "token = ffsec:acme.api.credential\nplain = unchanged\npw: ffsec:acme.db.password\n"
    assert call("inject", stdin=template) == "token = fake-acme-token\nplain = unchanged\npw: fake-db-password\n"


def test_inject_from_file_to_file(call, tmp_home):
    source = tmp_home / "config.tmpl"
    target = tmp_home / "config.out"
    source.write_text("api-token: ffsec:other.service.key\n")
    assert call("inject", "-i", str(source), "-o", str(target)) == ""
    assert target.read_text() == "api-token: fake-other-key\n"


def test_inject_without_markers_leaves_the_text_unchanged(call, server):
    assert call("inject", stdin="no markers here\n") == "no markers here\n"
    assert server.requests == []


# run: it replaces the process with the command, so it is tried as a subprocess.

PRINT_ENV = "import os; print(os.environ.get('API_TOKEN')); print(os.environ.get('DB_PASSWORD'))"


def test_run_with_env(run_cli, server_config):
    result = run_cli(
        "run",
        "--env", "API_TOKEN=acme.api.credential",
        "--env", "DB_PASSWORD=acme.db.password",
        "--", sys.executable, "-c", PRINT_ENV,
        config_path=server_config,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "fake-acme-token\nfake-db-password\n"


def test_run_with_env_file(run_cli, server_config, tmp_home):
    env_file = tmp_home / "vars.env"
    env_file.write_text("# secrets for the command\n\nAPI_TOKEN=acme.api.credential\n DB_PASSWORD = acme.db.password \n")
    result = run_cli(
        "run", "--env-file", str(env_file),
        "--", sys.executable, "-c", PRINT_ENV,
        config_path=server_config,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "fake-acme-token\nfake-db-password\n"


def test_run_passes_the_exit_code_of_the_command(run_cli, server_config):
    result = run_cli("run", "--", sys.executable, "-c", "import sys; sys.exit(7)", config_path=server_config)
    assert result.returncode == 7


def test_run_with_malformed_env(run_cli, server_config):
    result = run_cli("run", "--env", "API_TOKEN", "--", "echo", "COMMAND-OUTPUT", config_path=server_config)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ff-secrets: malformed --env (expected VAR=alias): API_TOKEN\n"


def test_run_with_unknown_alias_does_not_start_the_command(run_cli, server_config):
    result = run_cli(
        "run", "--env", "API_TOKEN=no.such.alias", "--", "echo", "COMMAND-OUTPUT",
        config_path=server_config,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ff-secrets: unknown alias: no.such.alias\n"


# A server that answers with an HTTP error, or does not answer at all.

def test_http_error_with_body_shows_the_body(run_cli, server, server_config):
    server.error = (403, "access denied for this alias")
    result = run_cli("read", "acme.api.credential", config_path=server_config)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ff-secrets: access denied for this alias\n"


def test_http_error_without_body_shows_the_code(run_cli, server, server_config):
    server.error = (500, "")
    result = run_cli("list", config_path=server_config)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ff-secrets: server returned HTTP 500\n"


def test_inject_with_http_error_prints_nothing_of_the_text(run_cli, server, server_config):
    server.error = (500, "")
    result = run_cli("inject", stdin="token = ffsec:acme.api.credential\n", config_path=server_config)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ff-secrets: server returned HTTP 500\n"


def test_server_that_does_not_answer_times_out_after_5_seconds(run_cli, write_config, silent_endpoint):
    assert client.TIMEOUT_SECONDS == 5
    path = write_config(f"server-endpoint: {silent_endpoint}\n")
    start = time.monotonic()
    result = run_cli("read", "acme.api.credential", config_path=path, timeout=20)
    elapsed = time.monotonic() - start
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == f"ff-secrets: cannot reach server at {silent_endpoint}: timed out\n"
    assert 4.5 <= elapsed < 10
