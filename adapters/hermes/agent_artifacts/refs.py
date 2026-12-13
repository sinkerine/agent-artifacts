"""Durable SQLite WAL per-session artifact reference store for Hermes."""

from __future__ import annotations

import contextlib
import os
import sqlite3
from pathlib import Path
from typing import Mapping


def plugin_data_dir(env: Mapping[str, str] | None = None) -> Path:
    try:
        from plugins.plugin_storage import plugin_data_dir as hermes_plugin_data_dir  # type: ignore

        resolved = hermes_plugin_data_dir("agent-artifacts")
        if resolved:
            path = Path(resolved)
            path.mkdir(parents=True, exist_ok=True)
            return path
    except Exception:
        pass

    env_map = os.environ if env is None else env
    hermes_home = env_map.get("HERMES_HOME")
    if hermes_home:
        path = Path(hermes_home) / "plugin-data" / "agent-artifacts"
    else:
        home = env_map.get("HOME") or str(Path.home())
        xdg_state = env_map.get("XDG_STATE_HOME") or os.path.join(home, ".local/state")
        path = Path(xdg_state) / "agent-artifacts" / "hermes-refs"
    path.mkdir(parents=True, exist_ok=True)
    return path


class RefStore:
    """Thread/process-safe SQLite WAL store mapping (session_key, artifact_id) -> revision."""

    def __init__(self, db_path: str | Path | None = None, env: Mapping[str, str] | None = None) -> None:
        if db_path is None:
            self.db_path = plugin_data_dir(env=env) / "refs.sqlite3"
        else:
            self.db_path = Path(db_path)
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS session_refs (
                    session_key TEXT NOT NULL,
                    artifact_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    seq INTEGER NOT NULL,
                    PRIMARY KEY (session_key, artifact_id)
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_session_refs_order
                ON session_refs (session_key, seq DESC)
                """
            )

    def upsert_ref(self, session_key: str, artifact_id: str, revision: int) -> None:
        with contextlib.closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM session_refs WHERE session_key = ?",
                    (session_key,),
                ).fetchone()
                next_seq = int(row[0]) if row else 1
                conn.execute(
                    """
                    INSERT INTO session_refs (session_key, artifact_id, revision, seq)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(session_key, artifact_id) DO UPDATE SET
                        revision = excluded.revision,
                        seq = excluded.seq
                    """,
                    (session_key, artifact_id, revision, next_seq),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def list_refs(self, session_key: str) -> list[dict[str, Any]]:
        with contextlib.closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT artifact_id, revision
                FROM session_refs
                WHERE session_key = ?
                ORDER BY seq DESC
                """,
                (session_key,),
            ).fetchall()
        return [{"id": row[0], "revision": int(row[1])} for row in rows]

    def get_ref(self, session_key: str, artifact_id: str) -> dict[str, Any] | None:
        with contextlib.closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT artifact_id, revision
                FROM session_refs
                WHERE session_key = ? AND artifact_id = ?
                """,
                (session_key, artifact_id),
            ).fetchone()
        if row is None:
            return None
        return {"id": row[0], "revision": int(row[1])}
