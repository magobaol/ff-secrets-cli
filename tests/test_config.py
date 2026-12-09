"""The config file: missing, incomplete, path with '~' (the cases of #1)."""
from ff_secrets_cli import config


# The command line, run as a subprocess: exit code and stderr matter here.

def test_missing_config_names_the_file(tmp_home, run_cli):
    path = tmp_home / "no-such-file.yaml"
    result = run_cli("read", "acme.api.credential", config_path=path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == f"ff-secrets: config not found: {path} (it must set 'server-endpoint')\n"


def test_config_without_server_endpoint(write_config, run_cli):
    path = write_config("# no endpoint here\nother-key: value\n")
    result = run_cli("read", "acme.api.credential", config_path=path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr == "ff-secrets: missing 'server-endpoint' in config\n"


def test_tilde_in_config_path_is_expanded_in_the_message(tmp_home, run_cli):
    # HOME is the temporary directory, so '~' expands there.
    result = run_cli("read", "acme.api.credential", config_path="~/missing.yaml")
    assert result.returncode == 1
    expanded = tmp_home / "missing.yaml"
    assert result.stderr == f"ff-secrets: config not found: {expanded} (it must set 'server-endpoint')\n"
    assert "~" not in result.stderr


def test_run_without_env_needs_the_config(tmp_home, run_cli):
    path = tmp_home / "no-such-file.yaml"
    result = run_cli("run", "--", "echo", "COMMAND-OUTPUT", config_path=path)
    assert result.returncode == 1
    assert result.stdout == ""
    assert f"config not found: {path}" in result.stderr
    assert "COMMAND-OUTPUT" not in result.stderr


def test_inject_without_markers_needs_the_config(tmp_home, run_cli):
    path = tmp_home / "no-such-file.yaml"
    result = run_cli("inject", config_path=path, stdin="TEXT-WITHOUT-MARKERS\n")
    assert result.returncode == 1
    assert result.stdout == ""
    assert f"config not found: {path}" in result.stderr
    assert "TEXT-WITHOUT-MARKERS" not in result.stderr


# The config module, called directly.

def test_tilde_in_config_path_finds_the_file(tmp_home, server_config, monkeypatch):
    monkeypatch.setenv("FF_SECRETS_CONFIG", "~/config.yaml")
    assert config.config_path() == tmp_home / "config.yaml"
    assert config.build_resolver().read("acme.api.credential") == "fake-acme-token"


def test_config_path_is_read_at_each_call(write_config, monkeypatch):
    first = write_config("server-endpoint: http://127.0.0.1:1\n", name="first.yaml")
    second = write_config("server-endpoint: http://127.0.0.1:2\n", name="second.yaml")
    monkeypatch.setenv("FF_SECRETS_CONFIG", str(first))
    assert config.config_path() == first
    monkeypatch.setenv("FF_SECRETS_CONFIG", str(second))
    assert config.config_path() == second


def test_flat_yaml_ignores_comments_and_blank_lines(write_config):
    path = write_config(
        "# comment\n\nserver-endpoint: http://127.0.0.1:8666\nnot a pair\n  spaced-key :  spaced value  \n"
    )
    assert config._load_flat_yaml(path) == {
        "server-endpoint": "http://127.0.0.1:8666",
        "spaced-key": "spaced value",
    }
