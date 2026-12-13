# Event Bus · ihub Plugin

Local webhook catcher (**RequestBin**), `Trigger → Condition → Action` automation engine, and MCP event bus for [ihub](https://github.com/inkandcoin/ihub).

## Features

- **Rules Studio**: visual `Trigger → Condition → Action` cards with wildcard topic matching (`webhook.*`, `agent.*`), dot-path conditions (`eq`, `neq`, `contains`, `gt`, `lt`, `exists`, `regex`), per-rule cooldowns, 1-click starter presets, and instant **Test Fire**.
- **Built-in Actions**: native macOS Notification Center alerts (`notify`), ihub Wall Card alerts (`wall_alert`), local Markdown log appending (`log`), and local/remote HTTP webhooks (`http_call` with `{{title}}` / `{{payload.*}}` templating).
- **Local RequestBin**: instant webhook receiver at `POST/GET /api/event-bus/hook/<channel>` with live payload inspection, `curl` snippet generator, and 1-click **Replay**.
- **Agent Temporary Watchers (MCP)**: local AI agents (Claude Code, Codex, Gemini CLI) can register temporary watchers via `event_bus_watch` and read captured callbacks via `event_bus_events`.
- **ihub Native Faces**:
  - **Panel**: `GET /api/plugins/event-bus/panel`
  - **Wall Card**: live active rules, today's event count, active watchers, and latest 3 events
  - **HTTP API**: `/api/event-bus/snapshot`, `/api/event-bus/emit`, `/api/event-bus/hook/{channel}`, `/api/event-bus/rules`, `/api/event-bus/watchers`, `/api/event-bus/events`
  - **MCP Tools**: `event_bus_emit`, `event_bus_events`, `event_bus_watch`, `event_bus_rules`
  - **CLI**: `ihub event-bus` (status), `ihub event-bus emit`, `ihub event-bus tail`, `ihub event-bus rules`

## Install

From a local checkout:

```bash
ihub plugin install /Users/yifeitao/Projects/ihub/ihub-plugin-event-bus --id event-bus --force
```

Or once pushed to GitHub:

```bash
ihub plugin install ihub-plugins/ihub-plugin-event-bus
```

## Verify

```bash
python3 scripts/verify.py
```

## License

MIT.
