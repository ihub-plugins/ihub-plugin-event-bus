/* Event Bus Panel Controller */
(function () {
  const I18N = {
    en: {
      brand: 'Event Bus',
      rules: 'Rules',
      today: 'Today',
      watchers: 'Watchers',
      tabRules: 'Rules Studio',
      tabStream: 'Live Stream',
      tabBin: 'RequestBin',
      newRule: '+ New Rule',
      hActiveRules: 'Automation Rules',
      hPresets: 'One-Click Starter Presets',
      hWatchers: 'Temporary Agent Watchers (MCP)',
      hBinTitle: 'Local Webhook Catcher (RequestBin)',
      hBinSub: 'POST any JSON payload to capture & trigger rules',
      copyUrl: 'Copy URL',
      copied: 'Copied',
      testPing: 'Test Ping',
      emit: 'Emit',
      clear: 'Clear',
      noRules: 'No rules yet. Activate a starter preset below or create a custom rule.',
      noWatchers: 'No active temporary watchers. Agents can register one via MCP event_bus_watch.',
      noEvents: 'No events captured yet.',
      noWebhooks: 'No webhook payloads received yet. Click Test Ping or send a POST request.',
      addPreset: '+ Activate',
      testFire: 'Test',
      replay: 'Replay',
      del: 'Delete',
      fired: 'fired',
      hits: 'hits',
    },
    'zh-CN': {
      brand: '事件总线',
      rules: '活跃规则',
      today: '今日事件',
      watchers: '临时监听',
      tabRules: '规则编排',
      tabStream: '实时事件流',
      tabBin: 'Webhook 捕手',
      newRule: '+ 新建规则',
      hActiveRules: '自动化联动规则',
      hPresets: '一键启用预设模板',
      hWatchers: 'Agent 临时监听器（MCP）',
      hBinTitle: '本地 Webhook 捕手（RequestBin）',
      hBinSub: '向下方地址 POST 任意 JSON 即可实时捕获并触发联动规则',
      copyUrl: '复制地址',
      copied: '已复制',
      testPing: '测试推送',
      emit: '发送事件',
      clear: '清空',
      noRules: '暂无规则。可以直接点下方模板一键启用，或新建自定义规则。',
      noWatchers: '当前没有活跃的临时监听器。Agent 可通过 MCP 工具 event_bus_watch 注册监听。',
      noEvents: '暂无事件记录。',
      noWebhooks: '尚未捕获到 Webhook 请求。点击“测试推送”或用 curl 发一条试试。',
      addPreset: '+ 一键启用',
      testFire: '测试触发',
      replay: '重放',
      del: '删除',
      fired: '次触发',
      hits: '次命中',
    },
  };

  const state = {
    lang: 'en',
    hostTheme: '',
    view: 'rules',
    snapshot: null,
  };

  const $ = (id) => document.getElementById(id);
  const L = (k) => (I18N[state.lang] || I18N.en)[k] || I18N.en[k] || k;

  function escapeHtml(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function applyLang() {
    document.documentElement.lang = state.lang;
    $('brandTitle').textContent = L('brand');
    $('lRules').textContent = L('rules');
    $('lToday').textContent = L('today');
    $('lWatch').textContent = L('watchers');
    $('tabRules').textContent = L('tabRules');
    $('tabStream').textContent = L('tabStream');
    $('tabBin').textContent = L('tabBin');
    $('btnNewRule').textContent = L('newRule');
    $('hActiveRules').textContent = L('hActiveRules');
    $('hPresets').textContent = L('hPresets');
    $('hWatchers').textContent = L('hWatchers');
    $('hBinTitle').textContent = L('hBinTitle');
    $('hBinSub').textContent = L('hBinSub');
    $('btnCopyUrl').textContent = L('copyUrl');
    $('btnPingBin').textContent = L('testPing');
    $('btnEmit').textContent = L('emit');
    $('btnClear').textContent = L('clear');
  }

  async function detectLang() {
    try {
      const res = await fetch('/api/settings');
      if (res.ok) {
        const d = await res.json();
        const lang = String(d.ui_language || (d.settings && d.settings.ui_language) || '').toLowerCase();
        if (lang.startsWith('zh')) state.lang = 'zh-CN';
        else if (lang.startsWith('en')) state.lang = 'en';
      }
    } catch (_) {}
    applyLang();
  }

  function hookUrl() {
    const ch = ($('binChannel').value || 'dev').trim().replace(/[^A-Za-z0-9._-]/g, '') || 'dev';
    return `${window.location.origin}/api/event-bus/hook/${ch}`;
  }

  function updateBinBanner() {
    const url = hookUrl();
    $('binUrl').textContent = url;
    $('binCurl').textContent = `curl -X POST "${url}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"event":"build_done","status":"ok","title":"CI pipeline green"}'`;
  }

  function fmtTime(ts) {
    const d = new Date(ts);
    return d.toTimeString().slice(0, 8);
  }

  function render() {
    const snap = state.snapshot;
    if (!snap) return;
    const theme = state.hostTheme || snap.theme || 'dark';
    document.body.classList.toggle('light', theme === 'light');
    const s = snap.summary || {};
    $('sRules').textContent = String(s.rules_active ?? 0);
    $('sToday').textContent = String(s.events_today ?? 0);
    $('sWatch').textContent = String(s.watchers ?? 0);

    renderRules(snap.rules || []);
    renderPresets(snap.presets || []);
    renderWatchers(snap.watchers || []);
    renderEvents(snap.events || []);
    renderWebhooks((snap.events || []).filter((e) => e.source === 'webhook' || e.topic.startsWith('webhook.')));
  }

  function renderRules(rules) {
    const grid = $('rulesGrid');
    grid.innerHTML = '';
    if (!rules.length) {
      grid.innerHTML = `<div class="empty">${L('noRules')}</div>`;
      return;
    }
    for (const r of rules) {
      const card = document.createElement('div');
      card.className = 'card';
      const condNodes = (r.conditions || [])
        .map((c) => `<span class="arrow">→</span><span class="node cond">${escapeHtml(c.field)} ${escapeHtml(c.op)} ${escapeHtml(c.value)}</span>`)
        .join('');
      const actNodes = (r.actions || [])
        .map((a) => `<span class="arrow">→</span><span class="node action">${escapeHtml(a.type)}</span>`)
        .join('');
      card.innerHTML = `
        <div class="card-row">
          <span class="card-title">${escapeHtml(r.name)}</span>
          <span class="pill ${r.enabled ? 'ok' : ''}">${r.enabled ? 'ON' : 'OFF'} · ${r.fire_count} ${L('fired')}</span>
        </div>
        <div class="flow">
          <span class="node trigger">${escapeHtml(r.topic)}</span>${condNodes}${actNodes}
        </div>
        <div class="card-row" style="margin-top:4px">
          <button class="btn" data-act="toggle">${r.enabled ? 'Pause' : 'Enable'}</button>
          <div style="display:flex;gap:6px">
            <button class="btn" data-act="test">${L('testFire')}</button>
            <button class="btn danger" data-act="del">${L('del')}</button>
          </div>
        </div>
      `;
      card.querySelector('[data-act="toggle"]').onclick = async () => {
        await fetch('/api/event-bus/rules', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ...r, enabled: !r.enabled }),
        });
        poll();
      };
      card.querySelector('[data-act="test"]').onclick = async () => {
        await fetch(`/api/event-bus/rules/${encodeURIComponent(r.id)}/test`, { method: 'POST' });
        poll();
      };
      card.querySelector('[data-act="del"]').onclick = async () => {
        await fetch(`/api/event-bus/rules/${encodeURIComponent(r.id)}`, { method: 'DELETE' });
        poll();
      };
      grid.appendChild(card);
    }
  }

  function renderPresets(presets) {
    const grid = $('presetsGrid');
    grid.innerHTML = '';
    for (const p of presets) {
      const title = state.lang === 'zh-CN' && p.name_zh ? p.name_zh : p.name;
      const card = document.createElement('div');
      card.className = 'card';
      card.innerHTML = `
        <div class="card-row">
          <span class="card-title">${escapeHtml(title)}</span>
          <button class="btn primary">${L('addPreset')}</button>
        </div>
        <div class="flow">
          <span class="node trigger">${escapeHtml(p.topic)}</span>
          ${(p.actions || []).map((a) => `<span class="arrow">→</span><span class="node action">${escapeHtml(a.type)}</span>`).join('')}
        </div>
      `;
      card.querySelector('button').onclick = async () => {
        await fetch('/api/event-bus/rules', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: title,
            enabled: true,
            topic: p.topic,
            cooldown_sec: p.cooldown_sec || 0,
            conditions: p.conditions || [],
            actions: p.actions || [],
          }),
        });
        poll();
      };
      grid.appendChild(card);
    }
  }

  function renderWatchers(watchers) {
    const grid = $('watchersGrid');
    grid.innerHTML = '';
    if (!watchers.length) {
      grid.innerHTML = `<div class="empty">${L('noWatchers')}</div>`;
      return;
    }
    for (const w of watchers) {
      const card = document.createElement('div');
      card.className = 'card';
      const remMin = Math.max(0, Math.round((w.expires_ts - Date.now()) / 60000));
      card.innerHTML = `
        <div class="card-row">
          <span class="card-title">${escapeHtml(w.label)}</span>
          <span class="pill purple">${w.hit_count} ${L('hits')} · ${remMin}m</span>
        </div>
        <div class="card-row">
          <span class="node trigger">${escapeHtml(w.topic)}</span>
          <button class="btn danger">${L('del')}</button>
        </div>
      `;
      card.querySelector('button').onclick = async () => {
        await fetch(`/api/event-bus/watchers/${encodeURIComponent(w.id)}`, { method: 'DELETE' });
        poll();
      };
      grid.appendChild(card);
    }
  }

  function buildEventEl(e, allowReplay) {
    const el = document.createElement('div');
    el.className = 'event-item';
    const runsHtml = (e.runs || [])
      .map((r) => `<span class="pill ${r.ok ? 'ok' : 'alert'}">⚡ ${escapeHtml(r.rule_name)}</span>`)
      .join('');
    el.innerHTML = `
      <div class="event-head">
        <div class="event-left">
          <span class="muted mono">${fmtTime(e.ts)}</span>
          <span class="pill ${escapeHtml(e.severity)}">${escapeHtml(e.topic)}</span>
          <strong>${escapeHtml(e.title)}</strong>
          ${runsHtml}
        </div>
        <div style="display:flex;gap:6px;align-items:center">
          <span class="muted mono">${escapeHtml(e.source)}</span>
          ${allowReplay ? `<button class="btn" data-act="replay">${L('replay')}</button>` : ''}
        </div>
      </div>
      <pre class="code-box">${escapeHtml(JSON.stringify(e.payload, null, 2))}</pre>
    `;
    if (allowReplay) {
      el.querySelector('[data-act="replay"]').onclick = async () => {
        await fetch('/api/event-bus/emit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            topic: e.topic,
            source: 'replay',
            severity: e.severity,
            title: e.title,
            payload: e.payload,
          }),
        });
        poll();
      };
    }
    return el;
  }

  function renderEvents(events) {
    const list = $('streamList');
    list.innerHTML = '';
    if (!events.length) {
      list.innerHTML = `<div class="empty">${L('noEvents')}</div>`;
      return;
    }
    for (const e of events) list.appendChild(buildEventEl(e, false));
  }

  function renderWebhooks(hooks) {
    const list = $('binList');
    list.innerHTML = '';
    if (!hooks.length) {
      list.innerHTML = `<div class="empty">${L('noWebhooks')}</div>`;
      return;
    }
    for (const e of hooks) list.appendChild(buildEventEl(e, true));
  }

  async function poll() {
    try {
      const res = await fetch('/api/event-bus/snapshot?limit=60');
      if (!res.ok) return;
      state.snapshot = await res.json();
      render();
    } catch (err) {
      console.warn('event-bus poll failed:', err);
    }
  }

  // Tabs
  document.querySelectorAll('.tab').forEach((btn) => {
    btn.onclick = () => {
      document.querySelectorAll('.tab').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.view').forEach((v) => v.classList.remove('active'));
      btn.classList.add('active');
      state.view = btn.dataset.view;
      $(`view-${state.view}`).classList.add('active');
    };
  });

  // Emit composer
  $('btnEmit').onclick = async () => {
    const topic = ($('emitTopic').value || '').trim();
    if (!topic) return;
    await fetch('/api/event-bus/emit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        topic,
        title: ($('emitTitle').value || '').trim() || topic,
        severity: $('emitSev').value || 'info',
        payload: { emitted_from: 'panel' },
      }),
    });
    $('emitTitle').value = '';
    poll();
  };

  $('btnClear').onclick = async () => {
    await fetch('/api/event-bus/events', { method: 'DELETE' });
    poll();
  };

  // RequestBin controls
  $('binChannel').oninput = updateBinBanner;
  $('btnCopyUrl').onclick = async () => {
    try {
      await navigator.clipboard.writeText(hookUrl());
      $('btnCopyUrl').textContent = L('copied');
      setTimeout(() => ($('btnCopyUrl').textContent = L('copyUrl')), 1200);
    } catch (_) {}
  };
  $('btnPingBin').onclick = async () => {
    const ch = ($('binChannel').value || 'dev').trim().replace(/[^A-Za-z0-9._-]/g, '') || 'dev';
    await fetch(`/api/event-bus/hook/${encodeURIComponent(ch)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ event: 'test_ping', status: 'ok', title: `Ping on ${ch}`, ts: Date.now() }),
    });
    poll();
  };

  // Modal controls
  const closeModal = () => $('ruleModal').classList.remove('open');
  $('btnNewRule').onclick = () => $('ruleModal').classList.add('open');
  $('btnCloseModal').onclick = closeModal;
  $('btnCancelModal').onclick = closeModal;
  $('btnSaveRule').onclick = async () => {
    const name = ($('rName').value || '').trim();
    const topic = ($('rTopic').value || '').trim();
    if (!name || !topic) return;
    const cf = ($('rCondField').value || '').trim();
    const conditions = cf ? [{ field: cf, op: $('rCondOp').value, value: $('rCondVal').value }] : [];
    const atype = $('rActionType').value;
    const param = ($('rActionParam').value || '').trim() || '{{title}}';
    let action = { type: atype, message: param };
    if (atype === 'notify') action = { type: 'notify', title: name, message: param };
    else if (atype === 'log') action = { type: 'log', file: param.endsWith('.md') || param.endsWith('.log') ? param : 'event-bus.log.md' };
    else if (atype === 'http_call') action = { type: 'http_call', method: 'POST', url: param };

    await fetch('/api/event-bus/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, enabled: true, topic, conditions, actions: [action], cooldown_sec: 5 }),
    });
    $('rName').value = '';
    $('rTopic').value = '';
    $('rCondField').value = '';
    $('rActionParam').value = '';
    closeModal();
    poll();
  };

  // Host theme: the workbench posts { type: 'ihub:theme', theme } on load and on every switch.
  window.addEventListener('message', (e) => {
    if (e.source !== window.parent) return;
    const m = e.data;
    if (!m || m.type !== 'ihub:theme') return;
    if (m.theme !== 'light' && m.theme !== 'dark') return;
    state.hostTheme = m.theme;
    if (state.snapshot) render();
  });

  updateBinBanner();
  detectLang().then(() => {
    poll();
    setInterval(poll, 3000);
  });
})();
