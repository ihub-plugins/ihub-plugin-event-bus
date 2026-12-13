"""Event Bus adapter (standalone third-party ihub plugin).

Local webhook catcher (RequestBin), Trigger->Condition->Action automation engine,
and MCP event bus for ihub plugins and local AI coding agents.
"""

from __future__ import annotations

import datetime
import importlib.util
import json
import mimetypes
import pathlib
import sys
import time
from typing import Any

from fastapi import Body, Request
from fastapi.responses import FileResponse, JSONResponse

from ihub.plugin_api import ToolError, clip, ok, translator

_HERE = pathlib.Path(__file__).resolve().parent
_PANEL_DIR = _HERE / "panel"


def _load_impl(name: str):
    spec = importlib.util.spec_from_file_location(f"ihub_plugin_event_bus_{name}", _HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_STORE_MOD = _load_impl("event_bus_store")
_ENGINE_MOD = _load_impl("event_bus_engine")

t = translator("event-bus")

_STORE = _STORE_MOD.EventBusStore()
_ENGINE = _ENGINE_MOD.EventBusEngine(_STORE, _STORE_MOD.config_dir())

_ASSET_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
}

_ALLOWED_ASSETS = frozenset({"style.css", "app.js"})


def _today_start_ms() -> int:
    now = datetime.datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(midnight.timestamp() * 1000)


def _snapshot(limit: int = 50) -> dict[str, Any]:
    rules = _STORE.list_rules()
    active_rules = sum(1 for r in rules if r["enabled"])
    watchers = _STORE.list_watchers()
    events = _STORE.list_events(limit=limit)
    today_count = _STORE.count_events_since(_today_start_ms())
    webhooks = [e for e in events if e["source"] == "webhook" or e["topic"].startswith("webhook.")]
    return {
        "ok": True,
        "ts": int(time.time() * 1000),
        "theme": _STORE_MOD.host_theme(),
        "wall_alert": _ENGINE.last_wall_alert(),
        "summary": {
            "rules_total": len(rules),
            "rules_active": active_rules,
            "events_today": today_count,
            "watchers": len(watchers),
            "webhooks_recent": len(webhooks),
        },
        "rules": rules,
        "presets": _ENGINE_MOD.STARTER_PRESETS,
        "watchers": watchers,
        "events": events,
    }


# ---------------------------------------------------------------- Wall card


HERO = """<!doctype html><meta charset="utf-8">
<style>
  :root { color-scheme: dark light; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 2px 1px 0; color: #e6e8ea; background: transparent;
    font: 12px/1.35 system-ui, -apple-system, "PingFang SC", sans-serif;
    -webkit-font-smoothing: antialiased; overflow: hidden;
    display: flex; flex-direction: column; height: 100vh; justify-content: space-between;
  }
  body.light { color: #14181d; }
  .counts { display: flex; align-items: baseline; gap: 14px; }
  .stat { display: flex; align-items: baseline; gap: 4px; }
  .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; align-self: center; }
  .dot.rules { background: #34d399; }
  .dot.ev { background: #38bdf8; }
  .dot.watch { background: #c084fc; }
  .num { font-size: 22px; font-weight: 450; letter-spacing: -0.5px; font-variant-numeric: tabular-nums; }
  .lbl { font-size: 10.5px; color: #93a0ad; }
  body.light .lbl, body.light .sub { color: #5c6773; }
  .list { display: flex; flex-direction: column; gap: 3px; margin-top: 4px; overflow: hidden; }
  .row { display: flex; align-items: center; gap: 6px; font-size: 11px; white-space: nowrap; overflow: hidden; }
  .pill { font-size: 9.5px; padding: 1px 5px; border-radius: 99px; background: rgba(56,189,248,.16); color: #38bdf8; flex: 0 0 auto; }
  .pill.warn { background: rgba(245,158,11,.22); color: #fbbf24; }
  .pill.alert { background: rgba(244,63,94,.22); color: #fb7185; }
  body.light .pill { color: #0284c7; }
  body.light .pill.warn { color: #b45309; }
  body.light .pill.alert { color: #be123c; }
  .title { overflow: hidden; text-overflow: ellipsis; opacity: .92; }
  .sub { font-size: 11px; color: #93a0ad; }
</style>
<div class="counts">
  <div class="stat"><i class="dot rules"></i><span class="num" id="nRules">0</span><span class="lbl" id="lRules"></span></div>
  <div class="stat"><i class="dot ev"></i><span class="num" id="nEv">0</span><span class="lbl" id="lEv"></span></div>
  <div class="stat"><i class="dot watch"></i><span class="num" id="nWatch">0</span><span class="lbl" id="lWatch"></span></div>
</div>
<div class="list" id="list"></div>
<script>
  const $ = (id) => document.getElementById(id)
  const paint = (msg) => {
    const d = msg.data || {}
    document.body.classList.toggle('light', msg.theme === 'light')
    const L = d.labels || {}
    $('nRules').textContent = String(d.rules ?? 0)
    $('nEv').textContent = String(d.events ?? 0)
    $('nWatch').textContent = String(d.watchers ?? 0)
    $('lRules').textContent = L.rules || 'Rules'
    $('lEv').textContent = L.events || 'Today'
    $('lWatch').textContent = L.watchers || 'Watch'
    const list = $('list')
    list.innerHTML = ''
    const items = Array.isArray(d.items) ? d.items : []
    if (!items.length) {
      const p = document.createElement('div')
      p.className = 'sub'
      p.textContent = L.quiet || ''
      list.append(p)
      return
    }
    for (const it of items.slice(0, 3)) {
      const row = document.createElement('div')
      row.className = 'row'
      const pill = document.createElement('span')
      pill.className = 'pill ' + (it.severity || '')
      pill.textContent = it.topic || 'event'
      const title = document.createElement('span')
      title.className = 'title'
      title.textContent = it.title || ''
      row.append(pill, title)
      list.append(row)
    }
  }
  addEventListener('message', (event) => {
    const msg = event.data
    if (!msg || msg.type !== 'ihub:cell') return
    paint(msg)
  })
</script>
"""


def _status() -> str:
    snap = _snapshot(limit=5)
    s = snap["summary"]
    if not s["events_today"]:
        return t("status.idle", rules=s["rules_active"])
    return t("status.active", events=s["events_today"], rules=s["rules_active"])


def _tiles() -> list[dict[str, Any]]:
    return [
        {
            "id": "event-bus.live",
            "zone": "status",
            "order": 60,
            "title": t("tile.title"),
            "source": "event-bus:live",
            "stale_after": 60,
            "refresh": 10,
            "href": "/?tool=event-bus",
            "group": "event-bus",
            "critical": False,
            "enabled": True,
            "params": {},
            "fetch": _fetch_tiles,
            "span": "md",
            "page": 1,
        }
    ]


def _fetch_tiles(specs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    snap = _snapshot(limit=6)
    s = snap["summary"]
    events = snap["events"]
    wall_alert = snap["wall_alert"]

    summary = (
        t("tile.summary", events=s["events_today"], rules=s["rules_active"], watchers=s["watchers"])
        if s["events_today"]
        else t("tile.empty", rules=s["rules_active"])
    )
    detail = [
        {
            "text": t(
                "tile.detail.row",
                sev=e["severity"].upper(),
                topic=clip(e["topic"], 18),
                title=clip(e["title"], 40),
            )
        }
        for e in events[:4]
    ]
    hero_items = [
        {
            "topic": clip(e["topic"], 16),
            "title": clip(e["title"], 40),
            "severity": e["severity"],
        }
        for e in events[:3]
    ]
    payload = ok(
        clip(summary, 80),
        status="warn" if wall_alert else "ok",
        detail=detail,
        updated_at=None,
        blocks=[
            {"label": t("tile.block.rules"), "value": str(s["rules_active"])},
            {"label": t("tile.block.events"), "value": str(s["events_today"])},
            {"label": t("tile.block.watchers"), "value": str(s["watchers"])},
        ],
        embed={
            "html": HERO,
            "data": {
                "rules": s["rules_active"],
                "events": s["events_today"],
                "watchers": s["watchers"],
                "items": hero_items,
                "labels": {
                    "rules": t("hero.rules"),
                    "events": t("hero.events"),
                    "watchers": t("hero.watchers"),
                    "quiet": t("hero.quiet"),
                },
            },
        },
    )
    return {spec["id"]: payload for spec in specs}


TOOL_META = {
    "ready": lambda: True,
    "status": _status,
    "tiles": _tiles,
}


# ---------------------------------------------------------------- HTTP routes


def _route_snapshot(limit: int = 50) -> dict[str, Any]:
    return _snapshot(limit=limit)


def _route_emit(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ToolError(t("err.bad_payload"))
    topic = str(payload.get("topic") or "").strip()
    if not topic:
        raise ToolError(t("err.topic_required"))
    ev = _ENGINE.emit(
        topic=topic,
        source=str(payload.get("source") or "api"),
        severity=str(payload.get("severity") or "info"),
        title=str(payload.get("title") or topic),
        payload=payload.get("payload") if "payload" in payload else {},
    )
    return {"ok": True, "event": ev}


async def _route_hook(channel: str, request: Request) -> dict[str, Any]:
    raw_bytes = await request.body()
    parsed: Any = {}
    if raw_bytes:
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw_text)
        except Exception:
            parsed = {"raw": raw_text[:8000]}
    query_params = dict(request.query_params)
    if query_params and isinstance(parsed, dict) and not parsed:
        parsed = query_params
    hdrs = {k: v for k, v in request.headers.items() if k.lower() not in ("cookie", "authorization")}
    title = f"POST /hook/{channel}"
    if isinstance(parsed, dict):
        hint = parsed.get("title") or parsed.get("message") or parsed.get("event") or parsed.get("status")
        if hint:
            title = f"{channel}: {clip(str(hint), 80)}"
    ev = _ENGINE.emit(
        topic=f"webhook.{channel}",
        source="webhook",
        severity="info",
        title=title,
        payload=parsed,
        headers=hdrs,
    )
    return {"ok": True, "received": True, "event": ev}


def _route_hook_get(channel: str, request: Request) -> dict[str, Any]:
    params = dict(request.query_params)
    hdrs = {k: v for k, v in request.headers.items() if k.lower() not in ("cookie", "authorization")}
    ev = _ENGINE.emit(
        topic=f"webhook.{channel}",
        source="webhook",
        severity="info",
        title=f"GET /hook/{channel}",
        payload=params,
        headers=hdrs,
    )
    return {"ok": True, "received": True, "event": ev}


def _route_events(topic: str = "", limit: int = 50, since_ts: int = 0) -> dict[str, Any]:
    return {
        "ok": True,
        "events": _STORE.list_events(topic_pattern=topic, limit=limit, since_ts=since_ts),
    }


def _route_events_clear() -> dict[str, Any]:
    deleted = _STORE.clear_events()
    return {"ok": True, "deleted": deleted}


def _route_rules_list() -> dict[str, Any]:
    return {
        "ok": True,
        "rules": _STORE.list_rules(),
        "presets": _ENGINE_MOD.STARTER_PRESETS,
    }


def _route_rules_save(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ToolError(t("err.bad_payload"))
    if not str(payload.get("name") or "").strip() or not str(payload.get("topic") or "").strip():
        raise ToolError(t("err.bad_rule"))
    saved = _STORE.save_rule(payload)
    return {"ok": True, "rule": saved}


def _route_rules_delete(rule_id: str) -> dict[str, Any]:
    if not _STORE.delete_rule(rule_id):
        raise ToolError(t("err.not_found", name=rule_id))
    return {"ok": True, "deleted": rule_id}


def _route_rules_test(rule_id: str) -> dict[str, Any]:
    rule = _STORE.get_rule(rule_id)
    if not rule:
        raise ToolError(t("err.not_found", name=rule_id))
    ev = _ENGINE.test_rule(rule)
    return {"ok": True, "event": ev}


def _route_watchers_list() -> dict[str, Any]:
    return {"ok": True, "watchers": _STORE.list_watchers()}


def _route_watchers_create(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(payload, dict) or not str(payload.get("topic") or "").strip():
        raise ToolError(t("err.topic_required"))
    w = _STORE.create_watcher(
        topic=str(payload["topic"]),
        label=str(payload.get("label") or ""),
        ttl_sec=int(payload.get("ttl_sec") or 1800),
    )
    return {"ok": True, "watcher": w}


def _route_watchers_delete(watcher_id: str) -> dict[str, Any]:
    if not _STORE.delete_watcher(watcher_id):
        raise ToolError(t("err.not_found", name=watcher_id))
    return {"ok": True, "deleted": watcher_id}


def _route_asset(name: str):
    if not name or "/" in name or "\\" in name or ".." in name or name not in _ALLOWED_ASSETS:
        return JSONResponse(status_code=404, content={"ok": False, "error": t("err.not_found", name=name)})
    target = (_PANEL_DIR / name).resolve()
    if _PANEL_DIR.resolve() not in target.parents or not target.is_file():
        return JSONResponse(status_code=404, content={"ok": False, "error": t("err.not_found", name=name)})
    media = _ASSET_TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return FileResponse(target, media_type=media)


# ---------------------------------------------------------------- MCP face


def mcp_emit(topic: str, title: str = "", severity: str = "info", payload_json: str = "{}") -> dict[str, Any]:
    if not topic.strip():
        raise ToolError(t("err.topic_required"))
    try:
        parsed = json.loads(payload_json) if payload_json.strip() else {}
    except Exception:
        raise ToolError(t("err.bad_payload"))
    ev = _ENGINE.emit(
        topic=topic.strip(),
        source="mcp",
        severity=severity,
        title=title or topic.strip(),
        payload=parsed,
    )
    return {"ok": True, "event": ev}


def mcp_events(topic: str = "", limit: int = 25, since_ts: int = 0) -> dict[str, Any]:
    return {
        "ok": True,
        "events": _STORE.list_events(topic_pattern=topic, limit=limit, since_ts=since_ts),
    }


def mcp_watch(topic: str, label: str = "", ttl_sec: int = 1800) -> dict[str, Any]:
    if not topic.strip():
        raise ToolError(t("err.topic_required"))
    w = _STORE.create_watcher(topic=topic.strip(), label=label, ttl_sec=ttl_sec)
    path_hint = (
        f"/api/event-bus/hook/{topic.split('.', 1)[1]}"
        if topic.startswith("webhook.")
        else "/api/event-bus/emit"
    )
    return {
        "ok": True,
        "watcher": w,
        "endpoint_path": path_hint,
    }


def mcp_rules() -> dict[str, Any]:
    return {"ok": True, "rules": _STORE.list_rules()}


# ---------------------------------------------------------------- CLI face


def _cli_status(limit: int = 10, json_out: bool = False) -> int:
    snap = _snapshot(limit=limit)
    if json_out:
        print(json.dumps(snap, ensure_ascii=False, indent=2))
        return 0
    s = snap["summary"]
    print(t("cli.header", rules=s["rules_active"], events=s["events_today"], watchers=s["watchers"]))
    events = snap["events"]
    if not events:
        print(t("cli.empty"))
        return 0
    for e in events[:limit]:
        ts_str = time.strftime("%H:%M:%S", time.localtime(e["ts"] / 1000))
        print(f"  {ts_str}  [{e['severity'].upper():5s}]  {clip(e['topic'], 20):20s}  {clip(e['title'], 52)}")
    return 0


def _cli_emit(
    topic: str,
    title: str = "",
    severity: str = "info",
    payload_json: str = "{}",
    json_out: bool = False,
) -> int:
    try:
        parsed = json.loads(payload_json) if payload_json.strip() else {}
    except Exception:
        raise ToolError(t("err.bad_payload"))
    ev = _ENGINE.emit(
        topic=topic.strip(),
        source="cli",
        severity=severity,
        title=title or topic.strip(),
        payload=parsed,
    )
    if json_out:
        print(json.dumps({"ok": True, "event": ev}, ensure_ascii=False, indent=2))
        return 0
    print(t("cli.emitted", topic=ev["topic"], id=ev["id"], runs=len(ev.get("runs") or [])))
    return 0


def _cli_tail(topic: str = "", limit: int = 20, json_out: bool = False) -> int:
    events = _STORE.list_events(topic_pattern=topic, limit=limit)
    if json_out:
        print(json.dumps({"ok": True, "events": events}, ensure_ascii=False, indent=2))
        return 0
    if not events:
        print(t("cli.empty"))
        return 0
    for e in events:
        ts_str = time.strftime("%H:%M:%S", time.localtime(e["ts"] / 1000))
        print(f"{ts_str}  [{e['severity'].upper():5s}]  {e['topic']:20s}  {e['title']}")
    return 0


def _cli_rules(json_out: bool = False) -> int:
    rules = _STORE.list_rules()
    if json_out:
        print(json.dumps({"ok": True, "rules": rules}, ensure_ascii=False, indent=2))
        return 0
    for r in rules:
        state = "ON " if r["enabled"] else "OFF"
        print(f"[{state}] {r['id']}  {r['name']}  ({r['topic']})  fired={r['fire_count']}")
    return 0
