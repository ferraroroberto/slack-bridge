"""Config: token resolution order and config.json validation."""

import json

import pytest

from bridge.config import (
    APP_TOKEN_ENV_VAR, BOT_TOKEN_ENV_VAR, SETTINGS_JSON_PATH_ENV_VAR,
    load_config, resolve_token,
)


def test_env_var_wins(monkeypatch, tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {BOT_TOKEN_ENV_VAR: "xoxb-from-file"}}))
    monkeypatch.setenv(SETTINGS_JSON_PATH_ENV_VAR, str(settings))
    monkeypatch.setenv(BOT_TOKEN_ENV_VAR, "xoxb-from-env")
    assert resolve_token(BOT_TOKEN_ENV_VAR) == "xoxb-from-env"

def test_settings_json_fallback(monkeypatch, tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"env": {APP_TOKEN_ENV_VAR: "xapp-from-file"}}))
    monkeypatch.setenv(SETTINGS_JSON_PATH_ENV_VAR, str(settings))
    monkeypatch.delenv(APP_TOKEN_ENV_VAR, raising=False)
    assert resolve_token(APP_TOKEN_ENV_VAR) == "xapp-from-file"

def test_missing_everywhere_is_none(monkeypatch, tmp_path):
    monkeypatch.setenv(SETTINGS_JSON_PATH_ENV_VAR, str(tmp_path / "nope.json"))
    monkeypatch.delenv(APP_TOKEN_ENV_VAR, raising=False)
    assert resolve_token(APP_TOKEN_ENV_VAR) is None


def _write_config(tmp_path, **overrides):
    data = {
        "allowed_users": ["U_ME"],
        "default_repo": "E:/automation/fleet-config",
        "command_allowlist": {"/system-map": "E:/automation/fleet-config"},
    }
    data.update(overrides)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path

def test_load_config_happy_path(tmp_path):
    config = load_config(_write_config(tmp_path))
    assert config.allowed_users == ["U_ME"]
    assert config.command_allowlist["/system-map"] == "E:/automation/fleet-config"
    assert config.claude_timeout_s == 1800

def test_empty_allowlist_refuses_to_start(tmp_path):
    with pytest.raises(ValueError, match="allowed_users"):
        load_config(_write_config(tmp_path, allowed_users=[]))

def test_missing_default_repo_refuses_to_start(tmp_path):
    with pytest.raises(ValueError, match="default_repo"):
        load_config(_write_config(tmp_path, default_repo=""))

def test_repo_config_json_is_loadable():
    # The committed config.json must always parse and validate.
    config = load_config()
    assert config.allowed_users
    assert config.default_repo
