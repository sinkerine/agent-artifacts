"""Hermes Agent tool handlers, pre_llm_call hook, and /artifacts command."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from typing import Any, Mapping
from urllib.parse import quote

from .client import ArtifactClientError, request, request_json
from .config import ConfigError, load_config
from .files import FileOperationError, capture, restore
from .refs import RefStore

_TEXT_LIMIT_BYTES = 65536


def _is_text(media_type: str) -> bool:
    return (
        media_type.startswith("text/")
        or media_type == "application/json"
        or media_type == "image/svg+xml"
    )


def _safe_session_key(session_key: str) -> str:
    digest = hashlib.sha256(session_key.encode("utf-8")).hexdigest()[:12]
    max_prefix = 255 - 1 - len(digest)
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", session_key.strip()).strip("._-") or "default"
    prefix = cleaned.encode("utf-8")[:max_prefix].decode("utf-8", errors="ignore").rstrip("._-") or "default"
    return f"{prefix}-{digest}"


def _truncate_utf8(data: bytes, max_bytes: int) -> tuple[str, bool]:
    if max_bytes <= 0:
        return "", bool(data)
    if len(data) > max_bytes:
        for end in range(max_bytes, max(0, max_bytes - 4), -1):
            try:
                return data[:end].decode("utf-8", errors="strict"), True
            except UnicodeDecodeError:
                continue
    raw_truncated = len(data) > max_bytes
    text = (data[:max_bytes] if raw_truncated else data).decode("utf-8", errors="replace")
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, raw_truncated
    for end in range(max_bytes, max(0, max_bytes - 4), -1):
        try:
            return encoded[:end].decode("utf-8", errors="strict"), True
        except UnicodeDecodeError:
            continue
    return "", True


def _extract_attr_or_key(obj: Any, *names: str) -> str | None:
    if obj is None:
        return None
    for name in names:
        val = obj.get(name) if isinstance(obj, Mapping) else getattr(obj, name, None)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def resolve_session_key(_ctx: Any = None, **kwargs: Any) -> str:
    for source in (kwargs, kwargs.get("session"), _ctx, getattr(_ctx, "session", None)):
        found = _extract_attr_or_key(
            source, "session_key", "session_id", "conversation_id", "task_id", "thread_id"
        )
        if found:
            return found
    env_session = os.environ.get("HERMES_SESSION_ID", "").strip()
    return env_session or "default"


def resolve_cwd(_ctx: Any = None, **kwargs: Any) -> str:
    for source in (kwargs, _ctx):
        found = _extract_attr_or_key(source, "cwd", "working_dir", "workspace")
        if found:
            return found
    return os.getcwd()


def _ctx_config(ctx: Any) -> Mapping[str, Any] | None:
    if ctx is None:
        return None
    getter = getattr(ctx, "get_config", None)
    if not callable(getter):
        return None
    try:
        config_path = getter("config_path", None)
    except TypeError:
        cfg = getter()
        return cfg if isinstance(cfg, Mapping) else None
    if isinstance(config_path, str) and config_path.strip():
        return {"config_path": config_path}
    return None


def _error_json(exc: Exception) -> str:
    if isinstance(exc, (ArtifactClientError, FileOperationError)):
        return json.dumps({"error": {"code": exc.code, "message": str(exc)}}, indent=2)
    if isinstance(exc, ConfigError):
        return json.dumps({"error": {"code": "CONFIG", "message": str(exc)}}, indent=2)
    if isinstance(exc, ValueError) and "not referenced" in str(exc):
        return json.dumps({"error": {"code": "NOT_REFERENCED", "message": str(exc)}}, indent=2)
    if isinstance(exc, RuntimeError) and "is unavailable:" in str(exc):
        return json.dumps({"error": {"code": "UNAVAILABLE", "message": str(exc)}}, indent=2)
    if isinstance(exc, (KeyError, TypeError, ValueError)):
        return json.dumps({"error": {"code": "INVALID_INPUT", "message": "Invalid artifact tool input."}}, indent=2)
    if isinstance(exc, OSError):
        return json.dumps(
            {
                "error": {
                    "code": "UNEXPECTED_IO",
                    "message": "Filesystem operation failed; check destination path and permissions.",
                }
            },
            indent=2,
        )
    return json.dumps(
        {
            "error": {
                "code": "INTERNAL",
                "message": "Artifact tool operation failed; check inputs and retry.",
            }
        },
        indent=2,
    )


def _referenced(store: RefStore, session_key: str, artifact_id: str) -> dict[str, Any]:
    ref = store.get_ref(session_key, artifact_id)
    if not ref:
        raise ValueError(
            "Artifact is not referenced in this session; list this session's artifacts first."
        )
    return ref


def _metadata(config: Mapping[str, Any], artifact_id: str, revision: int) -> dict[str, Any]:
    try:
        return request_json(config, f"api/artifacts/{artifact_id}/revisions/{revision}")
    except ArtifactClientError as exc:
        raise RuntimeError(
            f"Referenced artifact {artifact_id} revision {revision} is unavailable: {exc}"
        ) from exc


class ArtifactPluginHandlers:
    """Stateful Hermes plugin handlers bound to a plugin context and RefStore."""

    def __init__(self, ctx: Any, ref_store: RefStore | None = None) -> None:
        self.ctx = ctx
        self.ref_store = ref_store or RefStore()

    def _load_config(self) -> dict[str, Any]:
        return load_config(ctx_config=_ctx_config(self.ctx))

    def pre_llm_call(self, *args: Any, **kwargs: Any) -> dict[str, str]:
        config = self._load_config()
        call_ctx = kwargs.get("ctx") or (args[0] if args and not isinstance(args[0], str) else None)
        session_key = resolve_session_key(call_ctx or self.ctx, **kwargs)
        work_path = os.path.join(config["workDir"], _safe_session_key(session_key), "<artifact-name>")
        guidance = (
            f"Artifacts: write explicit HTML/CSS/JS, React/TSX default-exported components, or Markdown files "
            f"under {work_path}. Publish with artifact_publish and an explicit file list including every local "
            f"import/asset. React imports: react, react-dom, lucide-react, recharts and public subpaths; "
            f"Tailwind utilities are bundled. Published snapshots are immutable. No sandbox: previews run "
            f"trusted code. No daemon is started by this plugin."
        )
        return {"context": guidance}

    def artifact_publish(self, args: Mapping[str, Any] | None = None, **kwargs: Any) -> str:
        try:
            params = dict(args) if isinstance(args, Mapping) else dict(kwargs)
            call_ctx = params.pop("ctx", None) or kwargs.get("ctx")
            config = self._load_config()
            session_key = resolve_session_key(call_ctx or self.ctx, **kwargs)
            cwd = resolve_cwd(call_ctx or self.ctx, **kwargs)

            artifact_id = params.get("id")
            parent_revision = (
                _referenced(self.ref_store, session_key, str(artifact_id))["revision"]
                if artifact_id
                else None
            )
            captured = capture(params, cwd, config["limits"])
            body: dict[str, Any] = {
                "title": params["title"],
                "kind": params["kind"],
                "entrypoint": captured["entrypoint"],
                "files": captured["files"],
                "parentRevision": parent_revision,
                "requestId": str(uuid.uuid4()),
            }
            if artifact_id is not None:
                body["id"] = artifact_id

            artifact = request_json(config, "api/artifacts/publish", body=body)
            self.ref_store.upsert_ref(session_key, artifact["id"], int(artifact["revision"]))
            return json.dumps(artifact, indent=2)
        except Exception as exc:
            return _error_json(exc)

    def artifact_list(self, args: Mapping[str, Any] | None = None, **kwargs: Any) -> str:
        try:
            call_ctx = (args.get("ctx") if isinstance(args, Mapping) else None) or kwargs.get("ctx")
            config = self._load_config()
            session_key = resolve_session_key(call_ctx or self.ctx, **kwargs)
            refs = self.ref_store.list_refs(session_key)
            artifacts = [_metadata(config, ref["id"], ref["revision"]) for ref in refs]
            return json.dumps({"artifacts": artifacts}, indent=2)
        except Exception as exc:
            return _error_json(exc)

    def artifact_get(self, args: Mapping[str, Any] | None = None, **kwargs: Any) -> str:
        try:
            params = dict(args) if isinstance(args, Mapping) else dict(kwargs)
            call_ctx = params.pop("ctx", None) or kwargs.get("ctx")
            config = self._load_config()
            session_key = resolve_session_key(call_ctx or self.ctx, **kwargs)
            cwd = resolve_cwd(call_ctx or self.ctx, **kwargs)

            artifact_id = str(params["id"])
            ref = _referenced(self.ref_store, session_key, artifact_id)
            rev = int(params.get("revision") or ref["revision"])
            artifact = _metadata(config, artifact_id, rev)

            remaining = _TEXT_LIMIT_BYTES
            truncated = False
            sources: list[dict[str, Any]] = []
            files_to_restore: list[tuple[str, bytes]] = []

            for info in artifact["files"]:
                encoded_path = "/".join(quote(part, safe="") for part in info["path"].split("/"))
                rel = f"api/artifacts/{artifact['id']}/revisions/{artifact['revision']}/source/{encoded_path}"
                data = request(config, rel)
                files_to_restore.append((info["path"], data))
                entry = dict(info)
                if _is_text(info["mediaType"]):
                    text, was_truncated = _truncate_utf8(data, remaining)
                    if was_truncated:
                        truncated = True
                    remaining = max(0, remaining - len(text.encode("utf-8")))
                    entry["text"] = text
                sources.append(entry)

            output: dict[str, Any] = {
                "artifact": artifact,
                "sources": sources,
                "sourceTextTruncated": truncated,
            }
            restore_to = params.get("restoreTo")
            if restore_to:
                output["restoredTo"] = restore(str(restore_to), files_to_restore, cwd=cwd)
            return json.dumps(output, indent=2)
        except Exception as exc:
            return _error_json(exc)

    def artifacts_command(self, args: str = "", **kwargs: Any) -> str:
        call_ctx = kwargs.get("ctx")
        config = self._load_config()
        trimmed = (args or "").strip()
        if not trimmed:
            return str(config["publicUrl"])
        session_key = resolve_session_key(call_ctx or self.ctx, **kwargs)
        ref = _referenced(self.ref_store, session_key, trimmed)
        artifact = _metadata(config, ref["id"], ref["revision"])
        return str(artifact["revisionUrl"])
