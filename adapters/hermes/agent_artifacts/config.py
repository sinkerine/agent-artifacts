"""Configuration loader and validator matching src/shared/config.ts."""

from __future__ import annotations

import errno
import json
import os
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

DEFAULT_LIMITS: dict[str, int] = {
    "maxFiles": 100,
    "maxTotalBytes": 10485760,
    "maxFileBytes": 5242880,
    "buildTimeoutMs": 30000,
}

_ALLOWED_KEYS = frozenset(
    {
        "schemaVersion",
        "bindAddress",
        "port",
        "publicUrl",
        "serviceUrl",
        "dataDir",
        "workDir",
        "limits",
    }
)


class ConfigError(ValueError):
    """Raised when agent-artifacts configuration is missing or invalid."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def config_path(
    ctx_config: Mapping[str, Any] | None = None,
    explicit: str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    env_map = os.environ if env is None else env
    if ctx_config is not None:
        cfg_path = ctx_config.get("config_path")
        if isinstance(cfg_path, str) and cfg_path.strip():
            return cfg_path.strip()
    if explicit:
        return explicit
    env_path = env_map.get("AGENT_ARTIFACTS_CONFIG")
    if env_path:
        return env_path
    home = env_map.get("HOME") or str(Path.home())
    xdg_config = env_map.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    return os.path.join(xdg_config, "agent-artifacts/config.json")


def normalize_url(value: Any) -> str:
    try:
        raw = str(value)
        parsed = urlparse(raw)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or "?" in raw
            or "#" in raw
        ):
            raise ValueError("invalid url")
        path = parsed.path.rstrip("/")
        return f"{parsed.scheme}://{parsed.netloc}{path}/"
    except Exception as exc:
        raise ConfigError(
            "URLs must be absolute HTTP(S) URLs, with an optional path prefix and no credentials/query/fragment."
        ) from exc


def parse_config(input_data: Any, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    if not isinstance(input_data, dict):
        raise ConfigError("Configuration must be a JSON object.")
    for key, value in input_data.items():
        if key not in _ALLOWED_KEYS:
            raise ConfigError(f"Unknown configuration field: {key}")
        if value is None:
            raise ConfigError(f"Invalid configuration field: {key}")

    env_map = os.environ if env is None else env
    home = env_map.get("HOME") or str(Path.home())
    xdg_data = env_map.get("XDG_DATA_HOME") or os.path.join(home, ".local/share")
    xdg_state = env_map.get("XDG_STATE_HOME") or os.path.join(home, ".local/state")

    data_dir = input_data.get("dataDir", os.path.join(xdg_data, "agent-artifacts"))
    work_dir = input_data.get("workDir", os.path.join(xdg_state, "agent-artifacts/work"))
    port = input_data.get("port", 4317)
    bind_address = input_data.get("bindAddress", "127.0.0.1")
    schema_version = input_data.get("schemaVersion", 1)

    if (
        schema_version != 1
        or isinstance(schema_version, bool)
        or not _is_int(port)
        or port < 0
        or port > 65535
        or not isinstance(bind_address, str)
        or not bind_address
    ):
        raise ConfigError("Expected schemaVersion 1, a bindAddress and port 0–65535.")

    public_url = normalize_url(input_data.get("publicUrl", "http://127.0.0.1:4317"))
    prefix = urlparse(public_url).path
    service_url = normalize_url(input_data.get("serviceUrl", f"http://127.0.0.1:{port}{prefix}"))
    if urlparse(service_url).path != prefix:
        raise ConfigError("serviceUrl and publicUrl must use the same path prefix.")

    for name, value in (("dataDir", data_dir), ("workDir", work_dir)):
        if not isinstance(value, str) or not os.path.isabs(value):
            raise ConfigError(f"{name} must be an absolute path.")

    raw_limits = input_data.get("limits")
    if raw_limits is not None and not isinstance(raw_limits, dict):
        raise ConfigError("limits must be an object.")
    limits = dict(DEFAULT_LIMITS)
    if raw_limits is not None:
        for key, value in raw_limits.items():
            if key not in DEFAULT_LIMITS or not _is_int(value) or value <= 0:
                raise ConfigError(f"Invalid limit: {key}")
            limits[key] = value

    return {
        "schemaVersion": 1,
        "bindAddress": bind_address,
        "port": port,
        "publicUrl": public_url,
        "serviceUrl": service_url,
        "dataDir": data_dir,
        "workDir": work_dir,
        "limits": limits,
    }


def load_config(
    ctx_config: Mapping[str, Any] | None = None,
    explicit: str | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    env_map = os.environ if env is None else env
    path = config_path(ctx_config=ctx_config, explicit=explicit, env=env_map)
    has_ctx_override = bool(
        ctx_config is not None
        and isinstance(ctx_config.get("config_path"), str)
        and ctx_config.get("config_path", "").strip()
    )
    has_explicit_source = bool(has_ctx_override or explicit or env_map.get("AGENT_ARTIFACTS_CONFIG"))
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as exc:
        if exc.errno == errno.ENOENT and not has_explicit_source:
            return parse_config({}, env=env_map)
        raise ConfigError(f"Cannot read configuration file {path}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError("Configuration contains invalid JSON.") from exc
    return parse_config(raw, env=env_map)
