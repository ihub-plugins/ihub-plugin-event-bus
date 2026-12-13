"""Rule evaluation and action execution engine for ihub Event Bus."""

from __future__ import annotations

import fnmatch
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import urllib.request
from typing import Any

_TMPL_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


STARTER_PRESETS: list[dict[str, Any]] = [
    {
        "preset_id": "agent-need-you",
        "name": "Agent Needs Input Alert",
        "name_zh": "Agent 等待确认弹窗提醒",
        "topic": "agent.need_you",
        "cooldown_sec": 30,
        "conditions": [],
        "actions": [
            {
                "type": "notify",
                "title": "ihub · Agent Needs You",
                "message": "{{title}} ({{payload.agent}})",
            },
            {
                "type": "wall_alert",
                "message": "{{title}}",
            },
        ],
    },
    {
        "preset_id": "net-notable-alert",
        "name": "Net Atlas Notable Connection",
        "name_zh": "网络地球仪异常外连告警",
        "topic": "net.notable",
        "cooldown_sec": 60,
        "conditions": [
            {"field": "payload.notable", "op": "gt", "value": 0},
        ],
        "actions": [
            {
                "type": "notify",
                "title": "Net Atlas Alert",
                "message": "{{title}}",
            },
            {
                "type": "log",
                "file": "event-bus-audit.md",
                "template": "- [{{severity}}] `{{topic}}` {{title}}",
            },
        ],
    },
    {
        "preset_id": "webhook-catcher",
        "name": "Webhook Catcher Notification",
        "name_zh": "本地 Webhook 到达提醒",
        "topic": "webhook.*",
        "cooldown_sec": 5,
        "conditions": [],
        "actions": [
            {
                "type": "notify",
                "title": "Webhook · {{topic}}",
                "message": "{{title}}",
            },
            {
                "type": "log",
                "file": "event-bus-webhooks.md",
                "template": "- `{{topic}}` {{title}}",
            },
        ],
    },
    {
        "preset_id": "memos-archive",
        "name": "Auto-Jot to Local Memos",
        "name_zh": "自动归档事件到 Memos",
        "topic": "archive.memo",
        "cooldown_sec": 0,
        "conditions": [],
        "actions": [
            {
                "type": "http_call",
                "method": "POST",
                "url": "/api/memos",
                "body": {"content": "[Event Bus] {{title}}"},
            }
        ],
    },
]


def _host_origin() -> str:
    port = os.environ.get("IHUB_PORT") or "8790"
    return os.environ.get("IHUB_ORIGIN") or f"http://localhost:{port}"


def _get_path(obj: Any, path: str) -> tuple[bool, Any]:
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return False, None
    return True, cur


def render_template(tmpl: str, event: dict[str, Any]) -> str:
    def _sub(match: re.Match[str]) -> str:
        key = match.group(1)
        ok_found, val = _get_path(event, key)
        if not ok_found or val is None:
            return ""
        if isinstance(val, (dict, list)):
            return json.dumps(val, ensure_ascii=False)
        return str(val)

    return _TMPL_RE.sub(_sub, str(tmpl or ""))


def evaluate_condition(cond: dict[str, Any], event: dict[str, Any]) -> bool:
    field = str(cond.get("field") or "").strip()
    op = str(cond.get("op") or "eq").strip().lower()
    expected = cond.get("value")
    if not field:
        return True
    exists, actual = _get_path(event, field)
    if op == "exists":
        return exists and actual is not None
    if not exists:
        return op == "neq"
    if op == "eq":
        return str(actual) == str(expected)
    if op == "neq":
        return str(actual) != str(expected)
    if op == "contains":
        return str(expected).lower() in str(actual).lower()
    if op == "regex":
        try:
            return bool(re.search(str(expected), str(actual)))
        except re.error:
            return False
    if op in ("gt", "gte", "lt", "lte"):
        try:
            a = float(actual)
            b = float(expected)
        except (TypeError, ValueError):
            return False
        if op == "gt":
            return a > b
        if op == "gte":
            return a >= b
        if op == "lt":
            return a < b
        return a <= b
    return False


class EventBusEngine:
    """Matches incoming events against rules & watchers and runs configured actions."""

    def __init__(self, store, log_dir: pathlib.Path) -> None:
        self.store = store
        self.log_dir = log_dir
        self._last_wall_alert: dict[str, Any] | None = None

    def last_wall_alert(self) -> dict[str, Any] | None:
        if not self._last_wall_alert:
            return None
        if (time.time() * 1000 - self._last_wall_alert["ts"]) > 15 * 60 * 1000:
            self._last_wall_alert = None
            return None
        return dict(self._last_wall_alert)

    def emit(
        self,
        *,
        topic: str,
        source: str = "api",
        severity: str = "info",
        title: str = "",
        payload: Any = None,
        headers: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_topic = str(topic or "").strip()
        clean_sev = severity if severity in ("info", "warn", "alert") else "info"
        clean_title = str(title or clean_topic).strip()[:160]
        clean_payload = payload if payload is not None else {}

        event = self.store.insert_event(
            topic=clean_topic,
            source=source,
            severity=clean_sev,
            title=clean_title,
            payload=clean_payload,
            headers=headers or {},
            runs=[],
        )

        matched_watchers = self.store.bump_matching_watchers(clean_topic)

        runs: list[dict[str, Any]] = []
        now_ms = int(time.time() * 1000)
        for rule in self.store.list_rules():
            if not rule["enabled"]:
                continue
            if not (fnmatch.fnmatch(clean_topic, rule["topic"]) or clean_topic == rule["topic"]):
                continue
            cooldown_ms = int(rule.get("cooldown_sec") or 0) * 1000
            if cooldown_ms > 0 and rule["last_fired_ts"] and (now_ms - rule["last_fired_ts"]) < cooldown_ms:
                continue
            conds = rule.get("conditions") or []
            if not all(evaluate_condition(c, event) for c in conds if isinstance(c, dict)):
                continue
            run_result = self._execute_rule(rule, event)
            runs.append(run_result)
            self.store.mark_rule_fired(rule["id"])

        if runs:
            self.store.update_event_runs(event["id"], runs)
            event["runs"] = runs

        event["matched_watchers"] = matched_watchers
        return event

    def test_rule(self, rule: dict[str, Any]) -> dict[str, Any]:
        synthetic_topic = rule["topic"].replace("*", "test")
        event = self.store.insert_event(
            topic=synthetic_topic,
            source="test",
            severity="info",
            title=f"Test fire: {rule['name']}",
            payload={"test": True, "rule_id": rule["id"], "notable": 1, "agent": "test-agent"},
            headers={},
            runs=[],
        )
        run_result = self._execute_rule(rule, event)
        self.store.update_event_runs(event["id"], [run_result])
        self.store.mark_rule_fired(rule["id"])
        event["runs"] = [run_result]
        return event

    def _execute_rule(self, rule: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        action_results: list[dict[str, Any]] = []
        for action in rule.get("actions") or []:
            if not isinstance(action, dict):
                continue
            action_results.append(self._run_action(action, event))
        return {
            "rule_id": rule["id"],
            "rule_name": rule["name"],
            "ts": int(time.time() * 1000),
            "ok": all(r.get("ok") for r in action_results) if action_results else True,
            "actions": action_results,
        }

    def _run_action(self, action: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        atype = str(action.get("type") or "").strip().lower()
        try:
            if atype == "notify":
                title = render_template(action.get("title") or "ihub Event Bus", event)
                msg = render_template(action.get("message") or "{{title}}", event)
                if sys.platform == "darwin":
                    t_esc = title.replace("\\", "\\\\").replace('"', '\\"')
                    m_esc = msg.replace("\\", "\\\\").replace('"', '\\"')
                    script = f'display notification "{m_esc}" with title "{t_esc}"'
                    subprocess.Popen(
                        ["osascript", "-e", script],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                return {"type": "notify", "ok": True, "detail": f"{title}: {msg}"}

            if atype == "log":
                fname = pathlib.Path(str(action.get("file") or "event-bus.log.md")).name
                target = self.log_dir / fname
                line = render_template(
                    action.get("template") or "- [{{severity}}] `{{topic}}` {{title}}",
                    event,
                )
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                with open(target, "a", encoding="utf-8") as fh:
                    fh.write(f"{stamp} {line}\n")
                return {"type": "log", "ok": True, "detail": str(target)}

            if atype == "wall_alert":
                msg = render_template(action.get("message") or "{{title}}", event)
                self._last_wall_alert = {
                    "ts": int(time.time() * 1000),
                    "topic": event["topic"],
                    "message": msg[:80],
                }
                return {"type": "wall_alert", "ok": True, "detail": msg}

            if atype == "http_call":
                raw_url = render_template(str(action.get("url") or ""), event).strip()
                url = f"{_host_origin()}{raw_url}" if raw_url.startswith("/") else raw_url
                method = str(action.get("method") or "POST").upper()
                if not url.startswith(("http://", "https://")):
                    return {"type": "http_call", "ok": False, "error": "URL must start with /, http://, or https://"}
                body_spec = action.get("body")
                data = None
                headers = {"User-Agent": "ihub-event-bus/0.1"}
                if method in ("POST", "PUT", "PATCH"):
                    if isinstance(body_spec, dict):
                        rendered = {
                            k: render_template(v, event) if isinstance(v, str) else v
                            for k, v in body_spec.items()
                        }
                    elif isinstance(body_spec, str) and body_spec.strip():
                        rendered = render_template(body_spec, event)
                    else:
                        rendered = event
                    data = (
                        rendered.encode("utf-8")
                        if isinstance(rendered, str)
                        else json.dumps(rendered, ensure_ascii=False).encode("utf-8")
                    )
                    headers["Content-Type"] = "application/json"
                req = urllib.request.Request(url, data=data, headers=headers, method=method)
                with urllib.request.urlopen(req, timeout=3.0) as resp:
                    code = getattr(resp, "status", 200)
                return {"type": "http_call", "ok": 200 <= code < 400, "detail": f"{method} {url} -> {code}"}

            return {"type": atype or "unknown", "ok": False, "error": f"Unknown action type: {atype}"}
        except Exception as exc:
            return {"type": atype, "ok": False, "error": str(exc)[:160]}
