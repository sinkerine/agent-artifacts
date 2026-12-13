"""U11 unit tests for the Hermes agent_artifacts plugin."""

from __future__ import annotations

import ast
import base64
import contextlib
import hashlib
import http.client
import io
import json
import os
import sqlite3
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "adapters" / "hermes"))

from agent_artifacts import register  # noqa: E402
from agent_artifacts.client import ArtifactClientError, request_json  # noqa: E402
from agent_artifacts.config import ConfigError, DEFAULT_LIMITS, config_path, load_config, parse_config  # noqa: E402
from agent_artifacts.files import FileOperationError, capture, restore, source_path  # noqa: E402
from agent_artifacts.refs import RefStore, plugin_data_dir  # noqa: E402
from agent_artifacts.tools import ArtifactPluginHandlers, resolve_session_key  # noqa: E402


def _tree_digest(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for entry in sorted(root.rglob("*")):
        rel = entry.relative_to(root).as_posix()
        if entry.is_dir():
            out[rel] = "<dir>"
        else:
            out[rel] = hashlib.sha256(entry.read_bytes()).hexdigest()
    return out


class FakeCtx:
    def __init__(self, session_id: str = "sess-1", cfg: dict | None = None) -> None:
        self.session_id = session_id
        self._cfg = cfg or {}
        self.tools: dict = {}
        self.hooks: dict = {}
        self.commands: dict = {}
        self.skills: dict = {}

    def get_config(self, key: str, default: object = None) -> object:
        return self._cfg.get(key, default)

    def register_tool(self, *, name, toolset, schema, handler, description="") -> None:
        self.tools[name] = {
            "toolset": toolset,
            "schema": schema,
            "handler": handler,
            "description": description,
        }

    def register_hook(self, name, handler) -> None:
        self.hooks[name] = handler

    def register_command(self, name, handler, description="", args_hint="") -> None:
        self.commands[name] = handler

    def register_skill(self, name, path) -> None:
        self.skills[name] = path


class TestU11HermesPluginUnit(unittest.TestCase):
    def test_stdlib_only_imports(self) -> None:
        plugin_dir = REPO_ROOT / "adapters" / "hermes" / "agent_artifacts"
        stdlib = sys.stdlib_module_names
        for py_file in sorted(plugin_dir.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(top, stdlib, f"Non-stdlib import {alias.name} in {py_file.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    top = (node.module or "").split(".")[0]
                    if py_file.name == "refs.py" and node.module == "plugins.plugin_storage":
                        continue
                    self.assertIn(top, stdlib, f"Non-stdlib import {node.module} in {py_file.name}")

    def test_manifest_and_register(self) -> None:
        manifest_path = REPO_ROOT / "adapters" / "hermes" / "agent_artifacts" / "plugin.yaml"
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 2)
        self.assertEqual(manifest["api_version"], 1)
        self.assertEqual(manifest["name"], "agent-artifacts")
        self.assertNotIn("provides_toolset", manifest)
        self.assertNotIn("settings", manifest)
        self.assertEqual(manifest["provides_tools"], ["artifact_publish", "artifact_list", "artifact_get"])
        self.assertEqual(manifest["provides_hooks"], ["pre_llm_call"])
        self.assertIsInstance(manifest["config_schema"], dict)
        self.assertEqual(manifest["config_schema"]["config_path"]["type"], "str")
        self.assertNotIn("type", manifest["config_schema"])
        self.assertNotIn("additionalProperties", manifest["config_schema"])
        self.assertEqual(manifest["python_dependencies"], [])

        ctx = FakeCtx()
        register(ctx)
        self.assertEqual(set(ctx.tools.keys()), {"artifact_publish", "artifact_list", "artifact_get"})
        for tool_name, tool in ctx.tools.items():
            self.assertEqual(tool["toolset"], "agent-artifacts")
            self.assertEqual(tool["schema"]["name"], tool_name)
            self.assertTrue(tool["schema"]["description"])
            self.assertIn("properties", tool["schema"]["parameters"])
        self.assertIn("pre_llm_call", ctx.hooks)
        self.assertIn("artifacts", ctx.commands)
        self.assertIn("agent-artifacts", ctx.skills)
        self.assertTrue(Path(ctx.skills["agent-artifacts"]).is_file())

    def test_ctx_config_supports_hermes_key_signature_and_zero_arg_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            store = RefStore(db_path=Path(tmp) / "refs.sqlite3")

            # Real Hermes PluginContext.get_config(key, default=None) signature
            hermes_ctx = FakeCtx(session_id="s-key", cfg={"config_path": str(cfg_path)})
            handlers = ArtifactPluginHandlers(hermes_ctx, ref_store=store)
            listed = json.loads(handlers.artifact_list({}, ctx=hermes_ctx))
            self.assertEqual(listed, {"artifacts": []})

            # Unset config_path returns default config without TypeError / INVALID_INPUT
            empty_ctx = FakeCtx(session_id="s-empty", cfg={})
            empty_handlers = ArtifactPluginHandlers(empty_ctx, ref_store=store)
            with mock.patch.dict(os.environ, {"AGENT_ARTIFACTS_CONFIG": str(cfg_path)}, clear=False):
                listed_empty = json.loads(empty_handlers.artifact_list({}, ctx=empty_ctx))
            self.assertEqual(listed_empty, {"artifacts": []})

            # Legacy 0-arg stub fallback
            class ZeroArgCtx:
                session_id = "s-zero"

                def get_config(self) -> dict:
                    return {"config_path": str(cfg_path)}

            zero_handlers = ArtifactPluginHandlers(ZeroArgCtx(), ref_store=store)
            listed_zero = json.loads(zero_handlers.artifact_list({}))
            self.assertEqual(listed_zero, {"artifacts": []})

    def test_config_parity_and_precedence(self) -> None:
        self.assertEqual(DEFAULT_LIMITS["maxFileBytes"], 5242880)
        cfg = parse_config(
            {
                "publicUrl": "https://example.test/artifacts",
                "serviceUrl": "http://127.0.0.1:9999/artifacts",
            },
            env={"HOME": "/home/tester"},
        )
        self.assertEqual(cfg["bindAddress"], "127.0.0.1")
        self.assertEqual(cfg["publicUrl"], "https://example.test/artifacts/")
        self.assertEqual(cfg["serviceUrl"], "http://127.0.0.1:9999/artifacts/")
        self.assertEqual(cfg["dataDir"], "/home/tester/.local/share/agent-artifacts")
        self.assertEqual(cfg["workDir"], "/home/tester/.local/state/agent-artifacts/work")
        self.assertEqual(cfg["limits"]["maxFileBytes"], 5242880)

        self.assertEqual(
            config_path(ctx_config={"config_path": "/from/ctx.json"}, env={"AGENT_ARTIFACTS_CONFIG": "/from/env.json"}),
            "/from/ctx.json",
        )
        self.assertEqual(
            config_path(ctx_config={}, explicit="/from/explicit.json", env={"AGENT_ARTIFACTS_CONFIG": "/from/env.json"}),
            "/from/explicit.json",
        )
        self.assertEqual(
            config_path(ctx_config={}, env={"AGENT_ARTIFACTS_CONFIG": "/from/env.json"}),
            "/from/env.json",
        )

        for bad in [
            {"unknown": 1},
            {"tokenFile": "/tmp/token"},
            {"port": -1},
            {"port": True},
            {"publicUrl": "ftp://x"},
            {"publicUrl": "https://x/p", "serviceUrl": "http://127.0.0.1/q"},
            {"limits": {"maxFiles": 0}},
            {"limits": {"maxFiles": True}},
            {"dataDir": "relative/path"},
        ]:
            with self.assertRaises(ConfigError):
                parse_config(bad, env={"HOME": "/home/tester"})

        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "missing.json")
            with self.assertRaises(ConfigError):
                load_config(ctx_config={"config_path": missing})
            default_cfg = load_config(env={"HOME": tmp, "XDG_CONFIG_HOME": os.path.join(tmp, "cfg")})
            self.assertEqual(default_cfg["port"], 4317)

    def test_capture_limits_symlinks_paths_and_atomic_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "src"
            src_dir.mkdir()
            (src_dir / "index.html").write_text("<h1>Hello</h1>", encoding="utf-8")
            (src_dir / "extra.txt").write_text("extra", encoding="utf-8")
            (src_dir / "image.png").write_bytes(b"\x00\xff\x01")
            (src_dir / "outside.txt").write_text("out", encoding="utf-8")
            sub = src_dir / "sub"
            sub.mkdir()
            (sub / "app.js").write_text("console.log(1)", encoding="utf-8")
            os.symlink(src_dir / "index.html", src_dir / "link.html")
            os.symlink(sub, src_dir / "symdir")

            captured = capture(
                {"entrypoint": "index.html", "files": ["index.html", "image.png"]},
                str(src_dir),
                DEFAULT_LIMITS,
            )
            self.assertEqual(captured["entrypoint"], "index.html")
            self.assertEqual(len(captured["files"]), 2)
            self.assertEqual(base64.b64decode(captured["files"][1]["base64"]), b"\x00\xff\x01")

            # Symlink file and intermediate symlink directory
            for bad_entry, bad_files in [
                ("link.html", ["link.html"]),
                ("index.html", ["index.html", "symdir/app.js"]),
            ]:
                with self.assertRaises(FileOperationError) as sym_err:
                    capture({"entrypoint": bad_entry, "files": bad_files}, str(src_dir), DEFAULT_LIMITS)
                self.assertEqual(sym_err.exception.code, "SYMLINK")

            # Limits: maxFiles, maxFileBytes, maxTotalBytes
            with self.assertRaises(FileOperationError) as mf_err:
                capture(
                    {"entrypoint": "index.html", "files": ["index.html", "extra.txt"]},
                    str(src_dir),
                    {"maxFiles": 1, "maxFileBytes": 1000, "maxTotalBytes": 1000},
                )
            self.assertEqual(mf_err.exception.code, "LIMIT")

            with self.assertRaises(FileOperationError) as mfb_err:
                capture(
                    {"entrypoint": "index.html", "files": ["index.html"]},
                    str(src_dir),
                    {"maxFiles": 10, "maxFileBytes": 4, "maxTotalBytes": 100},
                )
            self.assertEqual(mfb_err.exception.code, "LIMIT")

            with self.assertRaises(FileOperationError) as mtb_err:
                capture(
                    {"entrypoint": "index.html", "files": ["index.html", "extra.txt"]},
                    str(src_dir),
                    {"maxFiles": 10, "maxFileBytes": 100, "maxTotalBytes": 10},
                )
            self.assertEqual(mtb_err.exception.code, "LIMIT")

            # Duplicate normalized path, missing entrypoint, escape from entrypoint dir, missing file
            with self.assertRaises(FileOperationError) as dup_err:
                capture(
                    {"entrypoint": "index.html", "files": ["index.html", "./index.html"]},
                    str(src_dir),
                    DEFAULT_LIMITS,
                )
            self.assertEqual(dup_err.exception.code, "DUPLICATE")

            with self.assertRaises(FileOperationError) as ent_err:
                capture({"entrypoint": "index.html", "files": ["extra.txt"]}, str(src_dir), DEFAULT_LIMITS)
            self.assertEqual(ent_err.exception.code, "ENTRYPOINT")

            with self.assertRaises(FileOperationError) as esc_err:
                capture(
                    {"entrypoint": "sub/app.js", "files": ["sub/app.js", "outside.txt"]},
                    str(src_dir),
                    DEFAULT_LIMITS,
                )
            self.assertEqual(esc_err.exception.code, "INVALID_PATH")

            with self.assertRaises(FileOperationError) as miss_err:
                capture({"entrypoint": "missing.html", "files": ["missing.html"]}, str(src_dir), DEFAULT_LIMITS)
            self.assertEqual(miss_err.exception.code, "FILE")

            fifo_path = src_dir / "pipe.fifo"
            os.mkfifo(fifo_path)
            with self.assertRaises(FileOperationError) as fifo_err:
                capture({"entrypoint": "pipe.fifo", "files": ["pipe.fifo"]}, str(src_dir), DEFAULT_LIMITS)
            self.assertEqual(fifo_err.exception.code, "FILE")

            for bad_path in ["../x", "/x", "a/../x", "a\\b", ".agent-artifacts-tmp", "manifest.json"]:
                with self.assertRaises(FileOperationError):
                    source_path(bad_path)

            # Atomic restore + rejected destination byte-for-byte invariance
            dest = Path(tmp) / "restored"
            restore(
                str(dest),
                [(f["path"], base64.b64decode(f["base64"])) for f in captured["files"]],
            )
            self.assertEqual((dest / "image.png").read_bytes(), b"\x00\xff\x01")
            before_nonempty = _tree_digest(dest)
            with self.assertRaises(FileOperationError) as exists_err:
                restore(str(dest), [("other.txt", b"new")])
            self.assertEqual(exists_err.exception.code, "RESTORE_EXISTS")
            self.assertEqual(_tree_digest(dest), before_nonempty)

            empty_dir = Path(tmp) / "empty"
            empty_dir.mkdir()
            before_empty = _tree_digest(empty_dir)
            with self.assertRaises(FileOperationError) as empty_err:
                restore(str(empty_dir), [("other.txt", b"new")])
            self.assertEqual(empty_err.exception.code, "RESTORE_EXISTS")
            self.assertEqual(_tree_digest(empty_dir), before_empty)

    def test_restore_distinguishes_collision_from_other_mv_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "dest"
            fake_proc = mock.Mock(returncode=1, stderr="/secret/mv/path: Permission denied", stdout="")
            with mock.patch("subprocess.run", return_value=fake_proc):
                with self.assertRaises(FileOperationError) as err:
                    restore(str(dest), [("a.txt", b"hello")])
            self.assertNotEqual(err.exception.code, "RESTORE_EXISTS")
            self.assertEqual(err.exception.code, "RESTORE")
            self.assertNotIn("/secret/mv/path", str(err.exception))

    def test_client_transient_retry_preserves_request_id(self) -> None:
        cfg = {"serviceUrl": "http://127.0.0.1:4317/", "publicUrl": "http://127.0.0.1:4317/"}
        seen_bodies: list[bytes] = []

        class FakeResp:
            def __init__(self, payload: bytes) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def flaky_urlopen(req, timeout=35.0):
            seen_bodies.append(req.data)
            if len(seen_bodies) == 1:
                raise urllib.error.URLError("transient reset")
            return FakeResp(json.dumps({"id": "a1", "revision": 1}).encode("utf-8"))

        body = {"requestId": "11111111-1111-1111-1111-111111111111", "title": "T"}
        with mock.patch("urllib.request.urlopen", side_effect=flaky_urlopen):
            res = request_json(cfg, "api/artifacts/publish", body=body)
        self.assertEqual(res["revision"], 1)
        self.assertEqual(len(seen_bodies), 2)
        self.assertEqual(seen_bodies[0], seen_bodies[1])
        self.assertEqual(json.loads(seen_bodies[0].decode())["requestId"], body["requestId"])

        # Double transport failure raises 503 UNAVAILABLE without spawning a daemon
        with (
            mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")),
            mock.patch("subprocess.Popen") as mock_popen,
            mock.patch("subprocess.run") as mock_run,
        ):
            with self.assertRaises(ArtifactClientError) as err:
                request_json(cfg, "api/artifacts/publish", body=body)
            self.assertEqual(err.exception.status, 503)
            self.assertEqual(err.exception.code, "UNAVAILABLE")
            self.assertEqual(mock_popen.call_count, 0)
            self.assertEqual(mock_run.call_count, 0)

        # HTTP 422 does not retry
        http_err = urllib.error.HTTPError(
            "http://127.0.0.1:4317/api/artifacts/publish",
            422,
            "Unprocessable",
            hdrs={},  # type: ignore[arg-type]
            fp=io.BytesIO(json.dumps({"error": {"code": "BUILD", "message": "bad tsx"}}).encode("utf-8")),
        )
        try:
            with mock.patch("urllib.request.urlopen", side_effect=http_err) as mocked:
                with self.assertRaises(ArtifactClientError) as err422:
                    request_json(cfg, "api/artifacts/publish", body=body)
                self.assertEqual(mocked.call_count, 1)
                self.assertEqual(err422.exception.code, "BUILD")
        finally:
            http_err.close()

    def test_client_retries_incomplete_read_preserving_request_id(self) -> None:
        cfg = {"serviceUrl": "http://127.0.0.1:4317/", "publicUrl": "http://127.0.0.1:4317/"}
        seen_bodies: list[bytes] = []

        class TruncatingResp:
            def read(self) -> bytes:
                raise http.client.IncompleteRead(b'{"id":', 20)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class OkResp:
            def read(self) -> bytes:
                return json.dumps({"id": "a1", "revision": 1}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def flaky_urlopen(req, timeout=35.0):
            seen_bodies.append(req.data)
            if len(seen_bodies) == 1:
                return TruncatingResp()
            return OkResp()

        body = {"requestId": "11111111-1111-1111-1111-111111111111", "title": "T"}
        with mock.patch("urllib.request.urlopen", side_effect=flaky_urlopen):
            res = request_json(cfg, "api/artifacts/publish", body=body)
        self.assertEqual(res["revision"], 1)
        self.assertEqual(len(seen_bodies), 2)
        self.assertEqual(seen_bodies[0], seen_bodies[1])

    def test_artifact_get_text_truncation_and_binary_omission(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "refs.sqlite3"
            store = RefStore(db_path=db_path)
            art_id = "22222222-2222-2222-2222-222222222222"
            store.upsert_ref("s1", art_id, 1)

            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            ctx = FakeCtx(session_id="s1", cfg={"config_path": str(cfg_path)})
            handlers = ArtifactPluginHandlers(ctx, ref_store=store)

            big_text = b"A" * 70000
            png_bytes = b"\x89PNG\r\n\x1a\n"
            fake_meta = {
                "schemaVersion": 1,
                "id": art_id,
                "revision": 1,
                "title": "Big",
                "kind": "html",
                "parentRevision": None,
                "createdAt": "2026-01-01T00:00:00Z",
                "entrypoint": "index.html",
                "files": [
                    {"path": "index.html", "bytes": len(big_text), "sha256": "0" * 64, "mediaType": "text/html"},
                    {"path": "pic.png", "bytes": len(png_bytes), "sha256": "1" * 64, "mediaType": "image/png"},
                ],
                "previewUrl": "http://127.0.0.1:4317/preview/x/latest",
                "revisionUrl": "http://127.0.0.1:4317/preview/x/1/index.html",
            }

            with (
                mock.patch("agent_artifacts.tools.request_json", return_value=fake_meta),
                mock.patch("agent_artifacts.tools.request", side_effect=[big_text, png_bytes]),
            ):
                out = json.loads(handlers.artifact_get({"id": art_id}, ctx=ctx))

            self.assertTrue(out["sourceTextTruncated"])
            self.assertEqual(len(out["sources"][0]["text"]), 65536)
            self.assertNotIn("text", out["sources"][1])

            # Non-ASCII UTF-8 multi-byte truncation (80,000 bytes, split mid-codepoint at 65,536)
            utf8_bytes = ("é" * 40000).encode("utf-8")
            with (
                mock.patch("agent_artifacts.tools.request_json", return_value=fake_meta),
                mock.patch("agent_artifacts.tools.request", side_effect=[utf8_bytes, png_bytes]),
            ):
                utf8_out = json.loads(handlers.artifact_get({"id": art_id}, ctx=ctx))

            self.assertTrue(utf8_out["sourceTextTruncated"])
            self.assertEqual(len(utf8_out["sources"][0]["text"]), 32768)
            self.assertNotIn("text", utf8_out["sources"][1])

    def test_artifact_get_utf8_truncation_splits_3byte_char_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "refs.sqlite3"
            store = RefStore(db_path=db_path)
            art_id = "22222222-2222-2222-2222-222222222222"
            store.upsert_ref("s1", art_id, 1)
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            ctx = FakeCtx(session_id="s1", cfg={"config_path": str(cfg_path)})
            handlers = ArtifactPluginHandlers(ctx, ref_store=store)

            three_byte_bytes = ("€" * 25000).encode("utf-8")  # 75,000 bytes; 65536 % 3 == 1
            fake_meta = {
                "schemaVersion": 1,
                "id": art_id,
                "revision": 1,
                "title": "Euro",
                "kind": "html",
                "parentRevision": None,
                "createdAt": "2026-01-01T00:00:00Z",
                "entrypoint": "index.html",
                "files": [
                    {"path": "index.html", "bytes": len(three_byte_bytes), "sha256": "0" * 64, "mediaType": "text/html"},
                ],
                "previewUrl": "http://127.0.0.1:4317/preview/x/latest",
                "revisionUrl": "http://127.0.0.1:4317/preview/x/1/index.html",
            }
            with (
                mock.patch("agent_artifacts.tools.request_json", return_value=fake_meta),
                mock.patch("agent_artifacts.tools.request", return_value=three_byte_bytes),
            ):
                out = json.loads(handlers.artifact_get({"id": art_id}, ctx=ctx))

            text = out["sources"][0]["text"]
            self.assertTrue(out["sourceTextTruncated"])
            self.assertLessEqual(len(text.encode("utf-8")), 65536)
            self.assertEqual(len(text.encode("utf-8")), 65535)
            self.assertNotIn("\ufffd", text)

    def test_artifact_get_malformed_utf8_respects_byte_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "refs.sqlite3"
            store = RefStore(db_path=db_path)
            art_id = "22222222-2222-2222-2222-222222222223"
            store.upsert_ref("s1", art_id, 1)
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            ctx = FakeCtx(session_id="s1", cfg={"config_path": str(cfg_path)})
            handlers = ArtifactPluginHandlers(ctx, ref_store=store)

            malformed_bytes = b"\xff" * 30000  # < 65536 raw, but 90,000 UTF-8 bytes after U+FFFD replacement
            fake_meta = {
                "schemaVersion": 1,
                "id": art_id,
                "revision": 1,
                "title": "Malformed",
                "kind": "html",
                "parentRevision": None,
                "createdAt": "2026-01-01T00:00:00Z",
                "entrypoint": "index.html",
                "files": [
                    {"path": "index.html", "bytes": len(malformed_bytes), "sha256": "0" * 64, "mediaType": "text/html"},
                ],
                "previewUrl": "http://127.0.0.1:4317/preview/x/latest",
                "revisionUrl": "http://127.0.0.1:4317/preview/x/1/index.html",
            }
            with (
                mock.patch("agent_artifacts.tools.request_json", return_value=fake_meta),
                mock.patch("agent_artifacts.tools.request", return_value=malformed_bytes),
            ):
                out = json.loads(handlers.artifact_get({"id": art_id}, ctx=ctx))

            text = out["sources"][0]["text"]
            self.assertTrue(out["sourceTextTruncated"])
            self.assertLessEqual(len(text.encode("utf-8")), 65536)

    def test_ref_store_wal_data_dir_precedence_and_session_fallback(self) -> None:
        plugin_tree_before = _tree_digest(REPO_ROOT / "adapters" / "hermes" / "agent_artifacts")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "refs.sqlite3"
            store = RefStore(db_path=db_path)
            with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(str(mode).lower(), "wal")

            store.upsert_ref("s1", "a1", 1)
            store.upsert_ref("s1", "a2", 1)
            store.upsert_ref("s1", "a1", 2)
            store.upsert_ref("s2", "a3", 1)

            self.assertEqual(store.list_refs("s1"), [{"id": "a1", "revision": 2}, {"id": "a2", "revision": 1}])
            self.assertEqual(store.list_refs("s2"), [{"id": "a3", "revision": 1}])
            self.assertIsNone(store.get_ref("s2", "a1"))
            self.assertEqual(store.get_ref("s1", "a1"), {"id": "a1", "revision": 2})

            reopened = RefStore(db_path=db_path)
            self.assertEqual(reopened.list_refs("s1"), [{"id": "a1", "revision": 2}, {"id": "a2", "revision": 1}])

            # plugin_data_dir precedence: plugins.plugin_storage > HERMES_HOME > XDG_STATE_HOME > HOME
            hermes_dir = plugin_data_dir(env={"HERMES_HOME": os.path.join(tmp, "hh"), "XDG_STATE_HOME": os.path.join(tmp, "xdg")})
            self.assertEqual(hermes_dir, Path(tmp) / "hh" / "plugin-data" / "agent-artifacts")
            xdg_dir = plugin_data_dir(env={"XDG_STATE_HOME": os.path.join(tmp, "xdg"), "HOME": tmp})
            self.assertEqual(xdg_dir, Path(tmp) / "xdg" / "agent-artifacts" / "hermes-refs")

            fake_plugins = types.ModuleType("plugins")
            fake_storage = types.ModuleType("plugins.plugin_storage")
            fake_storage.plugin_data_dir = lambda name: os.path.join(tmp, "ps", name)  # type: ignore[attr-defined]
            with mock.patch.dict(sys.modules, {"plugins": fake_plugins, "plugins.plugin_storage": fake_storage}):
                ps_dir = plugin_data_dir(env={"HERMES_HOME": os.path.join(tmp, "hh")})
            self.assertEqual(ps_dir, Path(tmp) / "ps" / "agent-artifacts")

        # session_id > conversation_id > task_id > default
        self.assertEqual(resolve_session_key(types.SimpleNamespace(session_id="s", conversation_id="c", task_id="t")), "s")
        self.assertEqual(resolve_session_key(types.SimpleNamespace(conversation_id="c", task_id="t")), "c")
        self.assertEqual(resolve_session_key(types.SimpleNamespace(task_id="t")), "t")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_session_key(types.SimpleNamespace()), "default")

        # Plugin install tree remains untouched
        self.assertEqual(_tree_digest(REPO_ROOT / "adapters" / "hermes" / "agent_artifacts"), plugin_tree_before)

    def test_tool_handlers_return_structured_json_errors_and_command_rejects_unreferenced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            ctx = FakeCtx(session_id="s1", cfg={"config_path": str(cfg_path)})
            handlers = ArtifactPluginHandlers(ctx, ref_store=RefStore(db_path=Path(tmp) / "refs.sqlite3"))

            unreferenced_id = "33333333-3333-3333-3333-333333333333"
            # Update on unreferenced ID returns structured JSON error, never raises
            pub_err = json.loads(
                handlers.artifact_publish(
                    {"id": unreferenced_id, "title": "X", "kind": "html", "entrypoint": "a.html", "files": ["a.html"]},
                    ctx=ctx,
                )
            )
            self.assertEqual(pub_err["error"]["code"], "NOT_REFERENCED")

            # artifact_get on unreferenced ID returns structured JSON error, never raises
            get_err = json.loads(handlers.artifact_get({"id": unreferenced_id}, ctx=ctx))
            self.assertEqual(get_err["error"]["code"], "NOT_REFERENCED")

            # /artifacts <unreferenced_id> raises ValueError
            with self.assertRaises(ValueError):
                handlers.artifacts_command(unreferenced_id, ctx=ctx)

    def test_colliding_session_ids_get_distinct_stable_workspaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            store = RefStore(db_path=Path(tmp) / "refs.sqlite3")
            ctx_a = FakeCtx(session_id="team/a", cfg={"config_path": str(cfg_path)})
            ctx_b = FakeCtx(session_id="team_a", cfg={"config_path": str(cfg_path)})
            handlers_a1 = ArtifactPluginHandlers(ctx_a, ref_store=store)
            handlers_a2 = ArtifactPluginHandlers(ctx_a, ref_store=store)
            handlers_b = ArtifactPluginHandlers(ctx_b, ref_store=store)

            g_a1 = handlers_a1.pre_llm_call(ctx=ctx_a)["context"]
            g_a2 = handlers_a2.pre_llm_call(ctx=ctx_a)["context"]
            g_b = handlers_b.pre_llm_call(ctx=ctx_b)["context"]
            self.assertEqual(g_a1, g_a2)
            self.assertNotEqual(g_a1, g_b)

    def test_long_and_multibyte_session_ids_produce_creatable_distinct_workspaces(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            store = RefStore(db_path=Path(tmp) / "refs.sqlite3")
            ids = ["a" * 243, "a" * 300, ("é" * 150) + "-tail"]
            paths: list[Path] = []
            for sid in ids:
                ctx = FakeCtx(session_id=sid, cfg={"config_path": str(cfg_path)})
                h1 = ArtifactPluginHandlers(ctx, ref_store=store)
                h2 = ArtifactPluginHandlers(ctx, ref_store=store)
                g1 = h1.pre_llm_call(ctx=ctx)["context"]
                g2 = h2.pre_llm_call(ctx=ctx)["context"]
                self.assertEqual(g1, g2)
                m = re.search(r"under (\S+)/<artifact-name>", g1)
                self.assertIsNotNone(m)
                assert m is not None
                ws = Path(m.group(1))
                self.assertLessEqual(len(ws.name.encode("utf-8")), 255)
                ws.mkdir(parents=True, exist_ok=True)
                self.assertTrue(ws.is_dir())
                paths.append(ws)
            self.assertEqual(len(set(paths)), len(ids))

    def test_unexpected_oserror_does_not_leak_sentinel_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(json.dumps({"dataDir": tmp, "workDir": tmp}), encoding="utf-8")
            store = RefStore(db_path=Path(tmp) / "refs.sqlite3")
            art_id = "44444444-4444-4444-4444-444444444444"
            store.upsert_ref("s1", art_id, 1)
            ctx = FakeCtx(session_id="s1", cfg={"config_path": str(cfg_path)})
            handlers = ArtifactPluginHandlers(ctx, ref_store=store)

            sentinel_file = Path(tmp) / "sentinel-parent-file"
            sentinel_file.write_text("not a dir", encoding="utf-8")
            fake_meta = {
                "schemaVersion": 1,
                "id": art_id,
                "revision": 1,
                "title": "X",
                "kind": "html",
                "parentRevision": None,
                "createdAt": "2026-01-01T00:00:00Z",
                "entrypoint": "index.html",
                "files": [
                    {"path": "index.html", "bytes": 4, "sha256": "0" * 64, "mediaType": "text/html"},
                ],
                "previewUrl": "http://127.0.0.1:4317/preview/x/latest",
                "revisionUrl": "http://127.0.0.1:4317/preview/x/1/index.html",
            }
            with (
                mock.patch("agent_artifacts.tools.request_json", return_value=fake_meta),
                mock.patch("agent_artifacts.tools.request", return_value=b"<h1>"),
            ):
                raw = handlers.artifact_get(
                    {"id": art_id, "restoreTo": str(sentinel_file / "dest")},
                    ctx=ctx,
                )
            parsed = json.loads(raw)
            self.assertIn("error", parsed)
            self.assertNotIn("sentinel-parent-file", raw)
            self.assertNotIn(tmp, raw)


if __name__ == "__main__":
    unittest.main()
