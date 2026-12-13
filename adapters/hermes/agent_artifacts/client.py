"""Stdlib HTTP client for the shared agent-artifacts service."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Any, Mapping
from urllib.parse import urljoin


class ArtifactClientError(RuntimeError):
    """Raised when the artifact HTTP service is unreachable or returns an error."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def request(
    config: Mapping[str, Any],
    path: str,
    body: Any = None,
    timeout: float = 35.0,
) -> bytes:
    url = urljoin(config["serviceUrl"], path)
    headers: dict[str, str] = {}
    data: bytes | None = None
    method = "GET"
    if body is not None:
        method = "POST"
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")

    attempts = 2 if body is not None else 1
    last_transport_error: Exception | None = None

    for _ in range(attempts):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            finally:
                exc.close()
            code = "SERVICE"
            message = f"HTTP {exc.code}"
            try:
                parsed = json.loads(raw.decode("utf-8"))
                err = parsed.get("error", {})
                if isinstance(err, dict):
                    code = str(err.get("code", code))
                    message = str(err.get("message", message))
            except Exception:
                pass
            raise ArtifactClientError(exc.code, code, message) from exc
        except (http.client.IncompleteRead, urllib.error.URLError, OSError, TimeoutError) as exc:
            last_transport_error = exc

    raise ArtifactClientError(
        503,
        "UNAVAILABLE",
        f"Artifact service unavailable. Check serviceUrl and start the service; "
        f"publication may have committed if interrupted. Gallery: {config['publicUrl']}",
    ) from last_transport_error


def request_json(
    config: Mapping[str, Any],
    path: str,
    body: Any = None,
    timeout: float = 35.0,
) -> Any:
    raw = request(config, path, body=body, timeout=timeout)
    return json.loads(raw.decode("utf-8"))
