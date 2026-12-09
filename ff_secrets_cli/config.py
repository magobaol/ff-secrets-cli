"""Loads the client config (flat YAML) and builds the resolver.

The client needs one setting: the ff-secrets-server endpoint.
"""
import os
from pathlib import Path

from .client import RemoteResolver
from .errors import FfSecretsError

DEFAULT_CONFIG_PATH = "~/.config/ff-secrets/config.yaml"


def config_path():
    """Path of the config file, read from FF_SECRETS_CONFIG at each call."""
    return Path(os.environ.get("FF_SECRETS_CONFIG", DEFAULT_CONFIG_PATH)).expanduser()


def _load_flat_yaml(path):
    """Parse a flat 'key: value' file. No nesting, no dependencies."""
    try:
        text = Path(path).read_text()
    except FileNotFoundError:
        raise FfSecretsError(f"config not found: {path} (it must set 'server-endpoint')")
    data = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        data[key.strip()] = value.strip()
    return data


def _settings():
    return _load_flat_yaml(config_path())


def build_resolver():
    return RemoteResolver(_settings().get("server-endpoint"))
