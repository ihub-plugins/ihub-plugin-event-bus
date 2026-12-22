"""SQLite persistence layer for ihub Event Bus."""

from __future__ import annotations

import json
import os
import pathlib
import sqlite3
import threading
import time
import uuid
from typing import Any


def config_dir() -> pathlib.Path:
    root = os.environ.get("IHUB_CONFIG_DIR") or str(pathlib.Path.home() / ".ihub")
    p = pathlib.Path(root).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> pathlib.Path:
    return config_dir() / "event-bus.db"


def host_theme() -> str:
    """Read ihub's active wall theme (``dark`` | ``light``) from ``wall.yaml``."""
    wall = config_dir() / "wall.yaml"
    try:
        for line in wall.read_text(encoding="utf-8", errors="ignore").splitlines():
            text = line.split("#", 1)[0].strip()
            if not text.startswith("theme:"):
                continue
            value = text.split(":", 1)[1].strip().strip("'\"").lower()
            if value in ("light", "dark"):
                return value
    except OSError:
        pass
    return "dark"


class EventBusStore:
    """Thread-safe SQLite store for events, rules, action runs, and temporary watchers."""

    def __init__(self, path: pathlib.Path | None = None) -> None:
        self._path = path or db_path()
        self._lock = threading.Lock()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock:
            conn = self._conn()
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id TEXT PRIMARY KEY,
                        ts INTEGER NOT NULL,
                        topic TEXT NOT NULL,
                        source TEXT NOT NULL,
                        severity TEXT NOT NULL,
                        title TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        headers_json TEXT NOT NULL,
                        runs_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts DESC);
                    CREATE INDEX IF NOT EXISTS idx_events_topic ON events(topic);

                    CREATE TABLE IF NOT EXISTS rules (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        enabled INTEGER NOT NULL,
                        topic TEXT NOT NULL,
                        conditions_json TEXT NOT NULL,
                        actions_json TEXT NOT NULL,
                        cooldown_sec INTEGER NOT NULL,
                        last_fired_ts INTEGER NOT NULL DEFAULT 0,
                        fire_count INTEGER NOT NULL DEFAULT 0,
                        created_ts INTEGER NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS watchers (
                        id TEXT PRIMARY KEY,
                        topic TEXT NOT NULL,
                        label TEXT NOT NULL,
                        created_ts INTEGER NOT NULL,
                        expires_ts INTEGER NOT NULL,
                        hit_count INTEGER NOT NULL DEFAULT 0
                    );
                    """
                )
                conn.commit()
            finally:
                conn.close()

    # ---------------- Events ----------------

    def insert_event(
        self,
        *,
        topic: str,
        source: str,
        severity: str,
        title: str,
        payload: Any,
        headers: dict[str, Any] | None = None,
        runs: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        ev_id = uuid.uuid4().hex[:12]
        ts = int(time.time() * 1000)
        ev = {
            "id": ev_id,
            "ts": ts,
            "topic": topic,
            "source": source,
            "severity": severity,
            "title": title,
            "payload": payload,
            "headers": headers or {},
            "runs": runs or [],
        }
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    INSERT INTO events (id, ts, topic, source, severity, title, payload_json, headers_json, runs_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev_id,
                        ts,
                        topic,
                        source,
                        severity,
                        title,
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(headers or {}, ensure_ascii=False),
                        json.dumps(runs or [], ensure_ascii=False),
                    ),
                )
                # Keep newest 1000 events
                conn.execute(
                    "DELETE FROM events WHERE id NOT IN (SELECT id FROM events ORDER BY ts DESC LIMIT 1000)"
                )
                conn.commit()
            finally:
                conn.close()
        return ev

    def update_event_runs(self, ev_id: str, runs: list[dict[str, Any]]) -> None:
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    "UPDATE events SET runs_json = ? WHERE id = ?",
                    (json.dumps(runs, ensure_ascii=False), ev_id),
                )
                conn.commit()
            finally:
                conn.close()

    def list_events(
        self,
        *,
        topic_pattern: str = "",
        limit: int = 50,
        since_ts: int = 0,
    ) -> list[dict[str, Any]]:
        import fnmatch

        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT * FROM events WHERE ts > ? ORDER BY ts DESC LIMIT ?",
                    (int(since_ts), max(1, min(500, int(limit) * (3 if topic_pattern else 1)))),
                ).fetchall()
            finally:
                conn.close()

        out: list[dict[str, Any]] = []
        pat = (topic_pattern or "").strip()
        for r in rows:
            if pat and not (fnmatch.fnmatch(r["topic"], pat) or pat in r["topic"]):
                continue
            out.append({
                "id": r["id"],
                "ts": r["ts"],
                "topic": r["topic"],
                "source": r["source"],
                "severity": r["severity"],
                "title": r["title"],
                "payload": _safe_json(r["payload_json"], {}),
                "headers": _safe_json(r["headers_json"], {}),
                "runs": _safe_json(r["runs_json"], []),
            })
            if len(out) >= limit:
                break
        return out

    def count_events_since(self, since_ts: int) -> int:
        with self._lock:
            conn = self._conn()
            try:
                row = conn.execute("SELECT COUNT(*) AS c FROM events WHERE ts >= ?", (int(since_ts),)).fetchone()
                return int(row["c"]) if row else 0
            finally:
                conn.close()

    def clear_events(self) -> int:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("DELETE FROM events")
                conn.commit()
                return int(cur.rowcount)
            finally:
                conn.close()

    # ---------------- Rules ----------------

    def list_rules(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT * FROM rules ORDER BY created_ts DESC").fetchall()
            finally:
                conn.close()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "enabled": bool(r["enabled"]),
                "topic": r["topic"],
                "conditions": _safe_json(r["conditions_json"], []),
                "actions": _safe_json(r["actions_json"], []),
                "cooldown_sec": int(r["cooldown_sec"]),
                "last_fired_ts": int(r["last_fired_ts"]),
                "fire_count": int(r["fire_count"]),
                "created_ts": int(r["created_ts"]),
            }
            for r in rows
        ]

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        for r in self.list_rules():
            if r["id"] == rule_id:
                return r
        return None

    def save_rule(self, rule: dict[str, Any]) -> dict[str, Any]:
        rid = str(rule.get("id") or "").strip() or uuid.uuid4().hex[:10]
        now = int(time.time() * 1000)
        existing = self.get_rule(rid)
        created_ts = existing["created_ts"] if existing else now
        last_fired_ts = existing["last_fired_ts"] if existing else 0
        fire_count = existing["fire_count"] if existing else 0
        rec = {
            "id": rid,
            "name": str(rule.get("name") or "").strip()[:80],
            "enabled": bool(rule.get("enabled", True)),
            "topic": str(rule.get("topic") or "").strip()[:80],
            "conditions": rule.get("conditions") if isinstance(rule.get("conditions"), list) else [],
            "actions": rule.get("actions") if isinstance(rule.get("actions"), list) else [],
            "cooldown_sec": max(0, min(86400, int(rule.get("cooldown_sec") or 0))),
            "last_fired_ts": last_fired_ts,
            "fire_count": fire_count,
            "created_ts": created_ts,
        }
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    """
                    INSERT INTO rules (id, name, enabled, topic, conditions_json, actions_json, cooldown_sec, last_fired_ts, fire_count, created_ts)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      name=excluded.name,
                      enabled=excluded.enabled,
                      topic=excluded.topic,
                      conditions_json=excluded.conditions_json,
                      actions_json=excluded.actions_json,
                      cooldown_sec=excluded.cooldown_sec
                    """,
                    (
                        rec["id"],
                        rec["name"],
                        1 if rec["enabled"] else 0,
                        rec["topic"],
                        json.dumps(rec["conditions"], ensure_ascii=False),
                        json.dumps(rec["actions"], ensure_ascii=False),
                        rec["cooldown_sec"],
                        rec["last_fired_ts"],
                        rec["fire_count"],
                        rec["created_ts"],
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        return rec

    def delete_rule(self, rule_id: str) -> bool:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def mark_rule_fired(self, rule_id: str) -> None:
        now = int(time.time() * 1000)
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    "UPDATE rules SET last_fired_ts = ?, fire_count = fire_count + 1 WHERE id = ?",
                    (now, rule_id),
                )
                conn.commit()
            finally:
                conn.close()

    # ---------------- Watchers ----------------

    def prune_watchers(self) -> None:
        now = int(time.time() * 1000)
        with self._lock:
            conn = self._conn()
            try:
                conn.execute("DELETE FROM watchers WHERE expires_ts <= ?", (now,))
                conn.commit()
            finally:
                conn.close()

    def list_watchers(self) -> list[dict[str, Any]]:
        self.prune_watchers()
        with self._lock:
            conn = self._conn()
            try:
                rows = conn.execute("SELECT * FROM watchers ORDER BY created_ts DESC").fetchall()
            finally:
                conn.close()
        return [
            {
                "id": r["id"],
                "topic": r["topic"],
                "label": r["label"],
                "created_ts": int(r["created_ts"]),
                "expires_ts": int(r["expires_ts"]),
                "hit_count": int(r["hit_count"]),
            }
            for r in rows
        ]

    def create_watcher(self, *, topic: str, label: str = "", ttl_sec: int = 1800) -> dict[str, Any]:
        wid = uuid.uuid4().hex[:10]
        now = int(time.time() * 1000)
        ttl = max(30, min(86400 * 7, int(ttl_sec or 1800)))
        exp = now + ttl * 1000
        rec = {
            "id": wid,
            "topic": topic.strip()[:80],
            "label": (label or topic).strip()[:80],
            "created_ts": now,
            "expires_ts": exp,
            "hit_count": 0,
        }
        with self._lock:
            conn = self._conn()
            try:
                conn.execute(
                    "INSERT INTO watchers (id, topic, label, created_ts, expires_ts, hit_count) VALUES (?, ?, ?, ?, ?, 0)",
                    (wid, rec["topic"], rec["label"], now, exp),
                )
                conn.commit()
            finally:
                conn.close()
        return rec

    def delete_watcher(self, watcher_id: str) -> bool:
        with self._lock:
            conn = self._conn()
            try:
                cur = conn.execute("DELETE FROM watchers WHERE id = ?", (watcher_id,))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    def bump_matching_watchers(self, topic: str) -> list[str]:
        import fnmatch

        watchers = self.list_watchers()
        matched = [w["id"] for w in watchers if fnmatch.fnmatch(topic, w["topic"]) or w["topic"] == topic]
        if matched:
            with self._lock:
                conn = self._conn()
                try:
                    for wid in matched:
                        conn.execute("UPDATE watchers SET hit_count = hit_count + 1 WHERE id = ?", (wid,))
                    conn.commit()
                finally:
                    conn.close()
        return matched


def _safe_json(text: str, default: Any) -> Any:
    try:
        return json.loads(text)
    except Exception:
        return default
