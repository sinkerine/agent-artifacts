"""I10 integration tests for Hermes agent_artifacts plugin against the real HTTP service."""

from __future__ import annotations

import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "adapters" / "hermes"))

from agent_artifacts import register  # noqa: E402


class FakeCtx:
    def __init__(self, session_id: str, config_path: str, cwd: str) -> None:
        self.session_id = session_id
        self._cfg = {"config_path": config_path}
        self.cwd = cwd
        self.tools: dict = {}
        self.hooks: dict = {}
        self.commands: dict = {}
        self.skills: dict = {}

    def get_config(self, key: str, default: object = None) -> object:
        return self._cfg.get(key, default)

    def register_tool(self, *, name, toolset, schema, handler, description="") -> None:
        self.tools[name] = handler

    def register_hook(self, name, handler) -> None:
        self.hooks[name] = handler

    def register_command(self, name, handler, description="", args_hint="") -> None:
        self.commands[name] = handler

    def register_skill(self, name, path) -> None:
        self.skills[name] = path


class TestI10HermesPluginIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.work_dir = self.root / "work"
        self.config_path = self.root / "config.json"
        self.project_dir = self.root / "project"
        self.project_dir.mkdir(parents=True)
        self.config_path.write_text(
            json.dumps(
                {
                    "schemaVersion": 1,
                    "bindAddress": "127.0.0.1",
                    "port": 0,
                    "publicUrl": "http://127.0.0.1:0/",
                    "serviceUrl": "http://127.0.0.1:0/",
                    "dataDir": str(self.data_dir),
                    "workDir": str(self.work_dir),
                }
            ),
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["HERMES_HOME"] = str(self.root / "hermes-home")
        os.environ["HERMES_HOME"] = env["HERMES_HOME"]
        self.proc = subprocess.Popen(
            ["node", str(REPO_ROOT / "dist" / "service" / "cli.js"), "serve", "--config", str(self.config_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        ready_line = self.proc.stdout.readline()
        if not ready_line:
            stderr = self.proc.stderr.read()
            raise RuntimeError(f"Service failed to start: {stderr}")
        ready = json.loads(ready_line)
        self.address = ready["address"]
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        cfg["publicUrl"] = self.address
        cfg["serviceUrl"] = self.address
        self.config_path.write_text(json.dumps(cfg), encoding="utf-8")

    def tearDown(self) -> None:
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.proc.stdout:
            self.proc.stdout.close()
        if self.proc.stderr:
            self.proc.stderr.close()
        self.tmp.cleanup()

    def test_full_hermes_lifecycle_and_shared_catalog(self) -> None:
        ctx1 = FakeCtx("hermes-s1", str(self.config_path), str(self.project_dir))
        register(ctx1)

        guidance = ctx1.hooks["pre_llm_call"](ctx=ctx1)["context"]
        match = re.search(r"under (\S+)/<artifact-name>", guidance)
        self.assertIsNotNone(match, f"Missing workDir in guidance: {guidance}")
        assert match is not None
        session_work_dir = Path(match.group(1))
        self.assertEqual(session_work_dir.parent, self.work_dir)
        self.assertRegex(session_work_dir.name, r"^hermes-s1-[0-9a-f]{12}$")

        # Publish HTML + React + Markdown from the exact guidance-returned workspace
        art_dir = session_work_dir / "demo"
        art_dir.mkdir(parents=True)
        self.assertTrue(session_work_dir.is_dir())
        (art_dir / "index.html").write_text("<h1>Hermes</h1>", encoding="utf-8")
        (art_dir / "img.png").write_bytes(b"\x89PNG\r\n\x1a\n")

        rev1 = json.loads(
            ctx1.tools["artifact_publish"](
                {
                    "title": "Hermes Demo",
                    "kind": "html",
                    "entrypoint": str(art_dir / "index.html"),
                    "files": [str(art_dir / "index.html"), str(art_dir / "img.png")],
                },
                ctx=ctx1,
            )
        )
        self.assertEqual(rev1["revision"], 1)
        self.assertIsNone(rev1["parentRevision"])
        self.assertEqual([f["path"] for f in rev1["files"]], ["index.html", "img.png"])

        # Update to revision 2
        (art_dir / "index.html").write_text("<h1>Hermes v2</h1>", encoding="utf-8")
        rev2 = json.loads(
            ctx1.tools["artifact_publish"](
                {
                    "id": rev1["id"],
                    "title": "Hermes Demo",
                    "kind": "html",
                    "entrypoint": str(art_dir / "index.html"),
                    "files": [str(art_dir / "index.html"), str(art_dir / "img.png")],
                },
                ctx=ctx1,
            )
        )
        self.assertEqual(rev2["revision"], 2)
        self.assertEqual(rev2["parentRevision"], 1)

        # React build failure preserves revision 2
        react_dir = session_work_dir / "react-demo"
        react_dir.mkdir(parents=True)
        (react_dir / "App.tsx").write_text("import React from 'react'; export default function App(){return <p>ok</p>}", encoding="utf-8")
        react1 = json.loads(
            ctx1.tools["artifact_publish"](
                {
                    "title": "Hermes React",
                    "kind": "react",
                    "entrypoint": str(react_dir / "App.tsx"),
                    "files": [str(react_dir / "App.tsx")],
                },
                ctx=ctx1,
            )
        )
        (react_dir / "App.tsx").write_text("import bad from 'lodash'; export default bad;", encoding="utf-8")
        build_err = json.loads(
            ctx1.tools["artifact_publish"](
                {
                    "id": react1["id"],
                    "title": "Hermes React",
                    "kind": "react",
                    "entrypoint": str(react_dir / "App.tsx"),
                    "files": [str(react_dir / "App.tsx")],
                },
                ctx=ctx1,
            )
        )
        self.assertEqual(build_err["error"]["code"], "BUILD")
        self.assertIn("Unsupported import lodash", build_err["error"]["message"])

        # Session 2 isolation
        ctx2 = FakeCtx("hermes-s2", str(self.config_path), str(self.project_dir))
        self.assertEqual(json.loads(ctx1.tools["artifact_list"]({}, ctx=ctx2))["artifacts"], [])
        get_err = json.loads(ctx1.tools["artifact_get"]({"id": rev1["id"]}, ctx=ctx2))
        self.assertEqual(get_err["error"]["code"], "NOT_REFERENCED")

        # /artifacts commands
        self.assertEqual(ctx1.commands["artifacts"]("", ctx=ctx1), self.address)
        self.assertEqual(ctx1.commands["artifacts"](rev1["id"], ctx=ctx1), rev2["revisionUrl"])
        with self.assertRaises(ValueError):
            ctx1.commands["artifacts"](rev1["id"], ctx=ctx2)

        # Restore + reject existing
        restore_dir = self.root / "restored"
        got = json.loads(ctx1.tools["artifact_get"]({"id": rev1["id"], "restoreTo": str(restore_dir)}, ctx=ctx1))
        self.assertEqual(got["restoredTo"], str(restore_dir))
        self.assertEqual((restore_dir / "img.png").read_bytes(), b"\x89PNG\r\n\x1a\n")
        restore_err = json.loads(ctx1.tools["artifact_get"]({"id": rev1["id"], "restoreTo": str(restore_dir)}, ctx=ctx1))
        self.assertEqual(restore_err["error"]["code"], "RESTORE_EXISTS")

        # Cross-adapter shared catalog: direct HTTP publish (Pi-style) appears in shared /api/artifacts
        req = urllib.request.Request(
            f"{self.address}api/artifacts/publish",
            data=json.dumps(
                {
                    "requestId": str(uuid.uuid4()),
                    "title": "Direct Shared",
                    "kind": "markdown",
                    "entrypoint": "note.md",
                    "parentRevision": None,
                    "files": [{"path": "note.md", "base64": "IyBTaGFyZWQ="}],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
        with urllib.request.urlopen(f"{self.address}api/artifacts", timeout=10) as catalog_resp:
            catalog = json.loads(catalog_resp.read().decode("utf-8"))
        titles = {item["title"] for item in catalog["artifacts"]}
        self.assertTrue({"Hermes Demo", "Hermes React", "Direct Shared"}.issubset(titles))

    def test_commit_then_truncated_response_retries_and_records_one_revision(self) -> None:
        upstream_url = self.address
        attempts = 0

        class TruncatingProxy(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def do_POST(self):
                nonlocal attempts
                attempts += 1
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                req = urllib.request.Request(
                    f"{upstream_url}{self.path.lstrip('/')}",
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    payload = resp.read()
                    status = resp.status
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if attempts == 1:
                    self.wfile.write(payload[:10])
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.wfile.write(payload)

            def do_GET(self):
                with urllib.request.urlopen(f"{upstream_url}{self.path.lstrip('/')}", timeout=10) as resp:
                    payload = resp.read()
                    self.send_response(resp.status)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

        proxy = http.server.HTTPServer(("127.0.0.1", 0), TruncatingProxy)
        port = proxy.server_address[1]
        thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            proxy_cfg = self.root / "proxy-config.json"
            proxy_url = f"http://127.0.0.1:{port}/"
            proxy_cfg.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "bindAddress": "127.0.0.1",
                        "port": port,
                        "publicUrl": proxy_url,
                        "serviceUrl": proxy_url,
                        "dataDir": str(self.data_dir),
                        "workDir": str(self.work_dir),
                    }
                ),
                encoding="utf-8",
            )
            ctx = FakeCtx("hermes-trunc", str(proxy_cfg), str(self.project_dir))
            register(ctx)
            art_dir = self.work_dir / "hermes-trunc" / "trunc-demo"
            art_dir.mkdir(parents=True, exist_ok=True)
            (art_dir / "index.html").write_text("<h1>Truncated</h1>", encoding="utf-8")
            res = json.loads(
                ctx.tools["artifact_publish"](
                    {
                        "title": "Truncated Retry",
                        "kind": "html",
                        "entrypoint": str(art_dir / "index.html"),
                        "files": [str(art_dir / "index.html")],
                    },
                    ctx=ctx,
                )
            )
            self.assertNotIn("error", res)
            self.assertEqual(res["revision"], 1)
            self.assertEqual(attempts, 2)
            listed = json.loads(ctx.tools["artifact_list"]({}, ctx=ctx))
            self.assertEqual(len(listed["artifacts"]), 1)
            self.assertEqual(listed["artifacts"][0]["revision"], 1)
            with urllib.request.urlopen(f"{self.address}api/artifacts/{res['id']}", timeout=10) as rev_resp:
                revs = json.loads(rev_resp.read().decode("utf-8"))["revisions"]
            self.assertEqual(len(revs), 1)
        finally:
            proxy.shutdown()
            proxy.server_close()
            thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
