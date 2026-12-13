#!/usr/bin/env python3
"""Standalone verification script for ihub-plugin-event-bus."""

from __future__ import annotations

import json
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def check_manifest_and_i18n() -> None:
    manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == 1
    assert manifest["id"] == "event-bus"
    assert (ROOT / manifest["presentation"]["panel"]).is_file()

    en = json.loads((ROOT / "locales" / "en.json").read_text(encoding="utf-8"))
    zh = json.loads((ROOT / "locales" / "zh-CN.json").read_text(encoding="utf-8"))
    assert set(en.keys()) == set(zh.keys()), f"Locale mismatch: {set(en) ^ set(zh)}"

    def walk(obj):
        if isinstance(obj, str) and obj.startswith("@"):
            k = obj[1:]
            assert k in en, f"Missing @key in en.json: {k}"
            assert k in zh, f"Missing @key in zh-CN.json: {k}"
        elif isinstance(obj, dict):
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(manifest)

    code = (ROOT / "plugin.py").read_text(encoding="utf-8")
    for m in re.finditer(r'\bt\(\s*"([^"]+)"', code):
        k = m.group(1)
        assert k in en, f"Missing t() key in en.json: {k}"
        assert k in zh, f"Missing t() key in zh-CN.json: {k}"

    for asset in ("index.html", "style.css", "app.js"):
        assert (ROOT / "panel" / asset).is_file(), f"Missing panel asset: {asset}"

    print("[ok] manifest, i18n parity, and panel assets verified")


def check_store_and_engine() -> None:
    import event_bus_engine as eng_mod
    import event_bus_store as store_mod

    with tempfile.TemporaryDirectory() as td:
        tdir = pathlib.Path(td)
        store = store_mod.EventBusStore(tdir / "event-bus.db")
        engine = eng_mod.EventBusEngine(store, tdir)

        # Create a rule with condition + log + wall_alert actions
        rule = store.save_rule({
            "name": "CI Failure Log",
            "enabled": True,
            "topic": "webhook.*",
            "cooldown_sec": 0,
            "conditions": [{"field": "payload.status", "op": "eq", "value": "failed"}],
            "actions": [
                {"type": "log", "file": "ci.md", "template": "- {{topic}}: {{title}}"},
                {"type": "wall_alert", "message": "Alert: {{title}}"},
            ],
        })
        assert rule["id"]

        # Register a temporary watcher
        watcher = store.create_watcher(topic="webhook.ci", label="CI Watch", ttl_sec=600)
        assert watcher["id"]

        # Emit non-matching condition event -> watcher hits, rule does not fire
        ev1 = engine.emit(topic="webhook.ci", source="webhook", title="Build green", payload={"status": "ok"})
        assert len(ev1["runs"]) == 0
        assert watcher["id"] in ev1["matched_watchers"]

        # Emit matching event -> rule fires and writes log + wall_alert
        ev2 = engine.emit(topic="webhook.ci", source="webhook", title="Build broken", payload={"status": "failed"})
        assert len(ev2["runs"]) == 1 and ev2["runs"][0]["ok"] is True
        assert (tdir / "ci.md").is_file()
        assert "Build broken" in (tdir / "ci.md").read_text(encoding="utf-8")
        assert engine.last_wall_alert() is not None

        watchers = store.list_watchers()
        assert watchers[0]["hit_count"] == 2
        print("[ok] store, rule matching, conditions, watchers, and actions verified")


if __name__ == "__main__":
    check_manifest_and_i18n()
    check_store_and_engine()
    print("ALL CHECKS PASSED")
