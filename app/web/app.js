(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);

  const state = {
    data: null,
    key: localStorage.getItem('tinsel_key') || '',
    unlocked: false,
    busy: null,
    selections: new Map(),
    afterUnlock: null,
  };

  class ApiError extends Error {
    constructor(message, code, status, payload) {
      super(message);
      this.code = code || 'error';
      this.status = status || 0;
      this.payload = payload || null;
    }
  }

  // ------------------------------------------------------------- utilities
  function create(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clear(node) {
    if (!node) return;
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function setText(id, text) {
    const node = $(id);
    if (node) node.textContent = text;
  }

  function show(node, visible) {
    if (node) node.classList.toggle('hidden', !visible);
  }

  function safeUrl(value) {
    if (typeof value !== 'string') return null;
    const trimmed = value.trim();
    if (!/^https?:\/\//i.test(trimmed) && !trimmed.startsWith('#')) return null;
    return trimmed;
  }

  function parseDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function relativeTime(value) {
    const date = parseDate(value);
    if (!date) return '—';
    const diff = Date.now() - date.getTime();
    if (diff < 0) return 'just now';
    if (diff < 60 * 1000) return 'just now';
    if (diff < 60 * 60 * 1000) return Math.floor(diff / 60000) + 'm ago';
    if (diff < 24 * 60 * 60 * 1000) return Math.floor(diff / 3600000) + 'h ago';
    if (diff < 7 * 24 * 60 * 60 * 1000) return Math.floor(diff / 86400000) + 'd ago';
    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  function fullDate(value) {
    const date = parseDate(value);
    if (!date) return '';
    return date.toLocaleString(undefined, {
      year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
    });
  }

  let toastTimer = null;
  function toast(message, kind) {
    const node = $('toast');
    if (!node) return;
    node.textContent = message;
    node.className = 'toast show' + (kind === 'error' ? ' is-error' : kind === 'warn' ? ' is-warn' : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => node.classList.remove('show'), 5200);
  }

  async function request(path, options = {}) {
    const headers = { Accept: 'application/json' };
    if (options.headers) Object.assign(headers, options.headers);
    if (options.body !== undefined) headers['Content-Type'] = 'application/json';
    if (state.key) headers['X-Tinsel-Key'] = state.key;
    let response;
    try {
      response = await fetch(path, {
        method: options.method || 'GET',
        headers,
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
        cache: 'no-store',
      });
    } catch (error) {
      throw new ApiError('Tinsel could not reach this Sprite. It may be waking up — try again in a moment.', 'network', 0);
    }
    let data = null;
    try { data = await response.json(); } catch (error) { data = null; }
    if (!response.ok) {
      if (response.status === 401) state.unlocked = false;
      const message = (data && data.message) || 'Request failed (' + response.status + ').';
      throw new ApiError(message, (data && data.error) || 'http_error', response.status, data);
    }
    return data;
  }

  // --------------------------------------------------------------- loading
  async function loadState(options = {}) {
    try {
      const data = await request('/api/state');
      state.data = data;
      state.unlocked = Boolean(data.operator && data.operator.authenticated);
      render(false);
      return data;
    } catch (error) {
      if (!options.silent) {
        setText('sprite-pill-text', 'Sprite unreachable');
        const pill = $('sprite-pill');
        if (pill) pill.className = 'pill pill-bad';
        const live = $('live-dot');
        if (live) live.className = 'live-dot bad';
        setText('sprite-status-text', 'Could not reach the Sprite');
        toast(error.message || 'Could not load Tinsel.', 'error');
      }
      throw error;
    }
  }

  // ------------------------------------------------------------- rendering
  function render(forceSettings) {
    if (!state.data) return;
    updateCodeLink();
    renderStatus();
    renderConnectors();
    renderSetupBanner();
    renderBrief();
    renderLists();
    renderActions();
    renderHistory();
    renderMemory();
    renderSettings(forceSettings);
    renderAuthControls();
    updateButtons();
  }

  function updateCodeLink() {
    const link = $('code-link');
    const url = safeUrl(state.data.app && state.data.app.code_url);
    if (!link) return;
    if (url && /^https?:\/\//i.test(url)) {
      link.href = url;
      link.classList.remove('hidden');
    } else {
      link.classList.add('hidden');
    }
  }

  function renderStatus() {
    const data = state.data;
    const gateway = data.gateway || {};
    const latest = data.latest_run;
    const settings = data.settings || {};
    const stats = data.stats || {};
    const githubConnected = data.connectors && data.connectors.github && data.connectors.github.status === 'connected';

    const pill = $('sprite-pill');
    const pillText = $('sprite-pill-text');
    const liveDot = $('live-dot');
    if (pill && pillText) {
      if (!gateway.ok) {
        pill.className = 'pill pill-bad';
        pillText.textContent = 'Gateway offline';
      } else {
        pill.className = 'pill pill-ok';
        pillText.textContent = 'Sprite connected';
      }
    }
    if (liveDot) liveDot.className = 'live-dot' + (!gateway.ok ? ' bad' : '');
    setText('sprite-status-text', gateway.ok ? 'Sprite awake · gateway linked' : 'Connector gateway unreachable');
    const lastRun = $('last-run-time');
    if (lastRun) {
      lastRun.textContent = latest ? relativeTime(latest.created_at) : 'No runs yet';
      lastRun.title = latest ? fullDate(latest.created_at) : '';
    }

    setText('stat-runs', String(stats.runs || 0));
    setText('stat-actions', String(stats.actions_delivered || 0));
    setText('stat-repos', String((settings.watch_repos || []).length));
    setText('gateway-state', gateway.ok ? 'Linked' : 'Offline');
    $('gateway-state').title = gateway.endpoint || '';
    void githubConnected;
  }

  function connectorDescription(provider, connector) {
    const status = connector.status || 'missing';
    const label = connector.display_name || provider;
    if (status === 'connected') {
      if (provider === 'github') {
        const login = state.data.github_user && state.data.github_user.login;
        return 'Connected' + (login ? ' as @' + login : '') + ' · key held by gateway';
      }
      if (provider === 'openrouter') {
        const model = (state.data.settings && state.data.settings.model) || 'openrouter/free';
        return 'Connected · ' + model;
      }
      return 'Connected · key held by gateway';
    }
    if (status === 'restricted') return 'Connected, but this Sprite is not allowed';
    if (status === 'available') return 'Not connected yet';
    if (status === 'gateway_unavailable') return 'Connector gateway is unreachable';
    return label + ' is not available in this org';
  }

  function renderConnectors() {
    const container = $('connector-list');
    if (!container) return;
    clear(container);
    const connectors = state.data.connectors || {};
    const providers = ['github', 'openrouter'];

    for (const provider of providers) {
      const connector = connectors[provider];
      if (!connector) continue;
      const row = create('div', 'connector-row');
      const status = connector.status || 'missing';
      row.appendChild(create('span', 'connector-dot ' + status));
      const text = create('div', 'connector-text');
      text.appendChild(create('strong', '', connector.display_name || provider));
      text.appendChild(create('span', '', connectorDescription(provider, connector)));
      row.appendChild(text);

      let linkUrl = null;
      let linkLabel = '';
      if (status === 'available') {
        linkUrl = safeUrl(connector.setup_url);
        linkLabel = 'Connect ↗';
      } else if (status === 'restricted') {
        linkUrl = safeUrl(connector.manage_url);
        linkLabel = 'Manage ↗';
      } else if (status === 'connected' && provider === 'github' && state.data.github_error) {
        linkUrl = safeUrl(connector.manage_url || connector.request_scopes_url);
        linkLabel = 'Fix ↗';
      }
      if (linkUrl && /^https?:\/\//i.test(linkUrl)) {
        const link = create('a', '', linkLabel);
        link.href = linkUrl;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        row.appendChild(link);
      }
      container.appendChild(row);
    }

    if (!providers.some((provider) => connectors[provider])) {
      container.appendChild(create('div', 'connector-row', 'Connector status is not available yet.'));
    }
  }

  function renderSetupBanner() {
    const banner = $('setup-banner');
    const title = $('setup-banner-title');
    const text = $('setup-banner-text');
    const link = $('setup-banner-link');
    if (!banner || !title || !text || !link) return;

    const data = state.data;
    const gateway = data.gateway || {};
    const github = (data.connectors && data.connectors.github) || {};
    const settings = data.settings || {};
    let message = null;
    let heading = '';
    let url = null;
    let linkText = '';
    let bad = false;

    if (!gateway.ok) {
      heading = 'Connector gateway unreachable';
      message = gateway.error || 'Tinsel could not reach the Sprites connector gateway.';
      bad = true;
    } else if (github.status === 'available') {
      heading = 'Connect GitHub to wake the elf';
      message = 'Tinsel needs the GitHub connector. Open Fly.io, authorize GitHub, allow the Sprite named tinsel, and save the access policy. Then refresh this page.';
      url = safeUrl(github.setup_url);
      linkText = 'Connect GitHub ↗';
    } else if (github.status === 'restricted') {
      heading = 'GitHub needs a policy tweak';
      message = github.reason || 'GitHub is connected, but this Sprite is not allowed to use it. Allow the name prefix tinsel and save.';
      url = safeUrl(github.manage_url);
      linkText = 'Manage connector ↗';
    } else if (github.status === 'connected' && data.github_error) {
      heading = 'GitHub needs a quick look';
      message = data.github_error;
      url = safeUrl(github.manage_url || github.request_scopes_url);
      linkText = 'Open connector ↗';
      bad = true;
    } else if (github.status !== 'connected') {
      heading = 'GitHub connector is not available yet';
      message = 'Add a GitHub connector under Sprites → Connectors in the Fly.io dashboard, allow the sprite named tinsel, then refresh.';
      bad = true;
    } else if (!(settings.watch_repos || []).length) {
      heading = 'Tell Tinsel which repos to watch';
      message = 'Unlock controls, add at least one owner/repo to the watchlist below, then press Run Tinsel.';
      url = '#settings';
      linkText = 'Open watchlist';
    }

    if (!message) {
      banner.classList.add('hidden');
      return;
    }
    banner.classList.remove('hidden');
    banner.classList.toggle('is-bad', bad);
    title.textContent = heading;
    text.textContent = message;
    if (url) {
      link.href = url;
      link.textContent = linkText;
      if (/^https?:\/\//i.test(url)) {
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
      } else {
        link.removeAttribute('target');
        link.removeAttribute('rel');
      }
      link.classList.remove('hidden');
    } else {
      link.classList.add('hidden');
    }
  }

  function renderBrief() {
    const latest = state.data.latest_run;
    const empty = $('brief-empty');
    const content = $('brief-content');
    const meta = $('brief-meta');
    if (meta) clear(meta);
    if (!latest) {
      show(empty, true);
      show(content, false);
      return;
    }
    show(empty, false);
    show(content, true);
    setText('brief-headline', latest.headline || 'Today’s brief');
    setText('brief-summary', latest.summary || '');

    const warnings = $('brief-warnings');
    if (warnings) {
      clear(warnings);
      const list = Array.isArray(latest.warnings) ? latest.warnings : [];
      list.forEach((warning) => warnings.appendChild(create('li', '', warning)));
      show(warnings, list.length > 0);
    }

    if (meta) {
      const plannerChip = create('span', 'meta-chip ' + (latest.planner === 'openrouter' ? 'gold' : ''));
      plannerChip.textContent = latest.planner === 'openrouter'
        ? 'OpenRouter via connector · ' + (latest.model || 'model')
        : 'Built-in triage · no LLM needed';
      meta.appendChild(plannerChip);
      const timeChip = create('span', 'meta-chip', relativeTime(latest.created_at));
      timeChip.title = fullDate(latest.created_at);
      meta.appendChild(timeChip);
      const itemChip = create('span', 'meta-chip', (latest.item_count || 0) + ' item' + ((latest.item_count || 0) === 1 ? '' : 's') + ' checked');
      meta.appendChild(itemChip);
    }
  }

  function buildEmpty(text, compact) {
    const wrap = create('div', 'empty-state' + (compact ? ' compact' : ''));
    wrap.appendChild(create('span', 'empty-mark', '✦'));
    wrap.appendChild(create('p', '', text));
    return wrap;
  }

  function buildItemCard(item, index) {
    const card = create('article', 'item');
    const top = create('div', 'item-top');
    top.appendChild(create('span', 'item-rank', String(index + 1)));
    top.appendChild(create('span', 'ref-chip', (item.repo || 'repo') + '#' + item.number));
    top.appendChild(create('span', 'kind-chip ' + (item.kind === 'pr' ? 'pr' : 'issue'), item.kind === 'pr' ? 'PR' : 'Issue'));
    card.appendChild(top);
    card.appendChild(create('h3', 'item-title', item.title || 'Untitled'));
    card.appendChild(create('p', 'item-why', item.why || 'Worth a look today.'));
    card.appendChild(create('div', 'item-next', item.next_step || 'Take a look and decide the next step.'));

    const foot = create('div', 'item-foot');
    const labels = Array.isArray(item.labels) ? item.labels.slice(0, 4) : [];
    labels.forEach((label) => foot.appendChild(create('span', 'label-chip', label)));
    const url = safeUrl(item.html_url);
    if (url) {
      const link = create('a', 'item-link', 'Open on GitHub ↗');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      foot.appendChild(link);
    }
    if (foot.childNodes.length) card.appendChild(foot);
    return card;
  }

  function renderLists() {
    const latest = state.data.latest_run;
    const pairs = [
      ['nice-list', latest ? (latest.nice || []) : null, 'Nothing on the Nice List today.', 'Run Tinsel to see what deserves your attention next.'],
      ['naughty-list', latest ? (latest.naughty || []) : null, 'Nothing on the Naughty List today.', 'Run Tinsel to spot what is quietly going stale.'],
    ];
    for (const [id, items, emptyText, noRunText] of pairs) {
      const container = $(id);
      if (!container) continue;
      clear(container);
      if (items === null) {
        container.appendChild(buildEmpty(noRunText, true));
        continue;
      }
      if (!items.length) {
        container.appendChild(buildEmpty(emptyText, true));
        continue;
      }
      items.forEach((item, index) => container.appendChild(buildItemCard(item, index)));
    }
  }

  function actionTypeLabel(type) {
    if (type === 'create_issue') return 'NEW ISSUE';
    if (type === 'comment') return 'COMMENT';
    if (type === 'label') return 'LABEL';
    return String(type || 'ACTION').toUpperCase();
  }

  function actionPreviewText(action) {
    if (action.type === 'label') {
      return 'Add labels: ' + (action.labels || []).join(', ');
    }
    if (action.type === 'comment') {
      return action.body || '';
    }
    if (action.type === 'create_issue') {
      const labels = (action.labels || []).length ? '\nLabels: ' + action.labels.join(', ') : '';
      return 'Title: ' + (action.title || '') + labels + '\n\n' + (action.body || '');
    }
    return '';
  }

  function renderActions() {
    const latest = state.data.latest_run;
    const actions = latest && Array.isArray(latest.actions) ? latest.actions : [];
    const pending = actions.filter((action) => action.status === 'pending');
    const pendingIds = new Set(pending.map((action) => action.id));
    for (const id of pendingIds) {
      if (!state.selections.has(id)) state.selections.set(id, true);
    }
    for (const id of Array.from(state.selections.keys())) {
      if (!pendingIds.has(id)) state.selections.delete(id);
    }

    const count = $('action-count');
    if (count) count.textContent = String(pending.length);
    const container = $('action-list');
    if (!container) return;
    clear(container);

    if (!latest) {
      container.appendChild(buildEmpty('No actions yet. Run Tinsel and any proposed labels, comments or issues will wait here for your approval.', true));
    } else if (!actions.length) {
      container.appendChild(buildEmpty('No actions proposed this run. Tinsel only sends labels, comments or new issues when they are clearly useful.', true));
    } else {
      actions.forEach((action) => container.appendChild(buildActionRow(action)));
    }
    updateActionFooter(pending);
  }

  function buildActionRow(action) {
    const row = create('article', 'action ' + (action.status || 'pending'));
    const checkWrap = create('div', 'action-check');
    if (action.status === 'pending') {
      const checkbox = create('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.actionId = String(action.id);
      checkbox.checked = state.selections.get(action.id) !== false;
      checkbox.setAttribute('aria-label', 'Select ' + actionTypeLabel(action.type) + ' for ' + (action.repo || 'repo'));
      checkWrap.appendChild(checkbox);
    } else {
      const mark = create('span', 'status-pill ' + action.status, action.status === 'done' ? '✓' : '!');
      checkWrap.appendChild(mark);
    }
    row.appendChild(checkWrap);

    const body = create('div', 'action-body');
    const head = create('div', 'action-head');
    head.appendChild(create('span', 'action-type ' + (action.type || 'label'), actionTypeLabel(action.type)));
    const target = (action.repo || 'repo') + (action.number ? '#' + action.number : ' · new issue');
    head.appendChild(create('span', 'ref-chip', target));
    head.appendChild(create('span', 'status-pill ' + (action.status || 'pending'), action.status || 'pending'));
    body.appendChild(head);

    if (action.reason) body.appendChild(create('p', 'action-reason', action.reason));
    const preview = actionPreviewText(action);
    if (preview) body.appendChild(create('pre', 'action-preview', preview));

    if (action.status === 'done' && action.result) {
      const result = create('div', 'action-result');
      const url = safeUrl(action.result.html_url);
      if (url) {
        result.appendChild(document.createTextNode('Delivered on GitHub. '));
        const link = create('a', '', 'View it ↗');
        link.href = url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        result.appendChild(link);
      } else {
        result.textContent = action.type === 'label'
          ? 'Labels applied: ' + ((action.result.applied || action.labels || []).join(', ') || 'done')
          : 'Delivered to GitHub.';
      }
      body.appendChild(result);
    } else if (action.status === 'failed') {
      const result = create('div', 'action-result error');
      const message = (action.result && action.result.message) || 'GitHub did not accept this action.';
      result.textContent = 'Failed: ' + message;
      body.appendChild(result);
    }
    row.appendChild(body);
    return row;
  }

  function selectedPendingActions(pending) {
    return pending.filter((action) => state.selections.get(action.id) !== false);
  }

  function updateActionFooter(pendingActions) {
    const latest = state.data && state.data.latest_run;
    const actions = latest && Array.isArray(latest.actions) ? latest.actions : [];
    const pending = pendingActions || actions.filter((action) => action.status === 'pending');
    const footer = $('action-footer');
    const note = $('action-selected-note');
    if (!footer || !note) return;
    if (!pending.length) {
      footer.classList.add('hidden');
      updateButtons();
      return;
    }
    footer.classList.remove('hidden');
    const selected = selectedPendingActions(pending).length;
    note.textContent = selected + ' of ' + pending.length + ' action' + (pending.length === 1 ? '' : 's') + ' selected';
    updateButtons();
  }

  function renderHistory() {
    const container = $('history-list');
    if (!container) return;
    clear(container);
    const runs = state.data.runs || [];
    if (!runs.length) {
      container.appendChild(buildEmpty('No runs yet. Tinsel will remember each brief here.', true));
      return;
    }
    runs.forEach((run) => {
      const row = create('div', 'stack-row');
      const top = create('div', 'stack-row-top');
      top.appendChild(create('span', 'status-pill ' + (run.planner === 'openrouter' ? 'done' : 'pending'), run.planner === 'openrouter' ? 'OpenRouter' : 'Built-in'));
      top.appendChild(create('span', 'stack-meta', relativeTime(run.created_at) + ' · ' + (run.trigger || 'manual')));
      if (run.pending_count) {
        top.appendChild(create('span', 'status-pill pending', run.pending_count + ' pending'));
      }
      row.appendChild(top);
      row.appendChild(create('strong', '', run.headline || 'Brief'));
      const counts = (run.nice ? run.nice.length : 0) + ' nice · ' + (run.naughty ? run.naughty.length : 0) + ' naughty · ' + (run.actions_count || 0) + ' action' + ((run.actions_count || 0) === 1 ? '' : 's');
      row.appendChild(create('p', '', counts));
      container.appendChild(row);
    });
  }

  function renderMemory() {
    const container = $('memory-list');
    if (!container) return;
    clear(container);
    const memories = state.data.memories || [];
    if (!memories.length) {
      container.appendChild(buildEmpty('Tinsel has not written any notes yet. Short facts worth carrying to the next run will appear here.', true));
      return;
    }
    memories.forEach((memory) => {
      const row = create('div', 'stack-row');
      const top = create('div', 'stack-row-top');
      top.appendChild(create('span', 'stack-meta', relativeTime(memory.created_at) + ' · ' + (memory.source || 'run')));
      row.appendChild(top);
      row.appendChild(create('strong', '', memory.note || ''));
      container.appendChild(row);
    });
  }

  function renderSettings(force) {
    const form = $('settings-form');
    const fieldset = $('settings-fieldset');
    const save = $('save-settings');
    const inline = $('unlock-inline');
    const hint = $('settings-hint');
    if (!form || !fieldset || !save) return;
    const settings = state.data.settings || {};
    const editing = form.contains(document.activeElement);
    if (force || !editing) {
      $('setting-repos').value = (settings.watch_repos || []).join('\n');
      $('setting-brief').value = settings.brief_repo || '';
      $('setting-model').value = settings.model || 'openrouter/free';
      $('setting-auto').checked = Boolean(settings.auto_apply);
    }
    fieldset.disabled = !state.unlocked || Boolean(state.busy);
    save.disabled = !state.unlocked || Boolean(state.busy);
    if (inline) {
      inline.classList.toggle('hidden', state.unlocked || !(state.data.operator && state.data.operator.required));
    }
    if (hint) {
      hint.textContent = state.unlocked
        ? 'Watched repos and actions are limited to the allowlist above. Changes apply to the next run.'
        : 'Unlock controls to edit Tinsel’s watchlist.';
    }
  }

  function renderAuthControls() {
    const btn = $('unlock-btn');
    if (!btn) return;
    const operator = state.data.operator || { required: true, authenticated: false };
    if (!operator.required) {
      btn.classList.add('hidden');
      return;
    }
    btn.classList.remove('hidden');
    btn.textContent = state.unlocked ? 'Lock controls' : 'Unlock controls';
  }

  function updateButtons() {
    const busy = Boolean(state.busy);
    document.querySelectorAll('[data-run-now]').forEach((button) => {
      button.disabled = busy;
      if (button.id === 'run-btn') {
        const label = button.querySelector('.btn-label');
        if (label) label.textContent = state.busy === 'run' ? 'Checking the workshop…' : 'Run Tinsel now';
        button.classList.toggle('is-busy', state.busy === 'run');
      } else {
        button.textContent = state.busy === 'run' ? 'Checking the workshop…' : 'Run Tinsel now';
      }
    });

    const apply = $('apply-btn');
    if (apply) {
      const latest = state.data && state.data.latest_run;
      const pending = latest && Array.isArray(latest.actions)
        ? latest.actions.filter((action) => action.status === 'pending')
        : [];
      const selected = selectedPendingActions(pending).length;
      apply.disabled = busy || selected === 0;
      apply.textContent = state.busy === 'apply'
        ? 'Sending to GitHub…'
        : (state.unlocked ? 'Approve & send selected' : 'Unlock & approve selected');
    }

    const save = $('save-settings');
    if (save) save.textContent = state.busy === 'save' ? 'Saving…' : 'Save changes';

    const keySubmit = $('key-submit');
    if (keySubmit) {
      keySubmit.disabled = state.busy === 'unlock';
      keySubmit.textContent = state.busy === 'unlock' ? 'Unlocking…' : 'Unlock controls';
    }
  }

  function setBusy(kind) {
    state.busy = kind;
    updateButtons();
    if (state.data) {
      renderSettings(false);
    }
  }

  // ------------------------------------------------------------- dialogs
  function openKeyDialog(afterUnlock) {
    state.afterUnlock = typeof afterUnlock === 'function' ? afterUnlock : null;
    const dialog = $('key-dialog');
    const input = $('key-input');
    const error = $('key-error');
    if (!dialog) return;
    if (error) error.classList.add('hidden');
    if (input) input.value = '';
    if (!dialog.open) {
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
    }
    if (input) setTimeout(() => input.focus(), 30);
  }

  function closeKeyDialog() {
    const dialog = $('key-dialog');
    state.afterUnlock = null;
    if (dialog && dialog.open) dialog.close();
    else if (dialog) dialog.removeAttribute('open');
  }

  // ------------------------------------------------------------- actions
  async function handleRun() {
    if (!state.unlocked) {
      openKeyDialog(handleRun);
      return;
    }
    if (state.busy) return;
    setBusy('run');
    try {
      const response = await request('/api/run', { method: 'POST', body: {} });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      state.selections.clear();
      render(true);
      const run = response.run || {};
      const actions = Array.isArray(run.actions) ? run.actions : [];
      const pending = actions.filter((action) => action.status === 'pending').length;
      const delivered = actions.filter((action) => action.status === 'done').length;
      if (pending) {
        toast('Brief ready — ' + pending + ' action' + (pending === 1 ? '' : 's') + ' waiting for your okay.', 'ok');
      } else if (delivered) {
        toast('Done — ' + delivered + ' action' + (delivered === 1 ? '' : 's') + ' sent to GitHub.', 'ok');
      } else {
        toast('Fresh brief ready.', 'ok');
      }
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleApply() {
    if (!state.unlocked) {
      openKeyDialog(handleApply);
      return;
    }
    if (state.busy) return;
    const latest = state.data && state.data.latest_run;
    if (!latest) return;
    const pending = (latest.actions || []).filter((action) => action.status === 'pending');
    const chosen = selectedPendingActions(pending);
    if (!chosen.length) {
      toast('Choose at least one action first.', 'warn');
      return;
    }
    setBusy('apply');
    try {
      const ids = chosen.map((action) => action.id);
      const response = await request('/api/apply', {
        method: 'POST',
        body: { run_id: latest.id, action_ids: ids },
      });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      ids.forEach((id) => state.selections.delete(id));
      render(false);
      const actions = (response.run && response.run.actions) || [];
      const chosenSet = new Set(ids);
      const processed = actions.filter((action) => chosenSet.has(action.id));
      const done = processed.filter((action) => action.status === 'done').length;
      const failed = processed.filter((action) => action.status === 'failed').length;
      if (failed) {
        toast('Sent ' + done + ' action' + (done === 1 ? '' : 's') + '; ' + failed + ' failed. Check Elf Post for details.', failed ? 'warn' : 'ok');
      } else {
        toast('Sent ' + done + ' action' + (done === 1 ? '' : 's') + ' to GitHub.', 'ok');
      }
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleSaveSettings(event) {
    if (event) event.preventDefault();
    if (!state.unlocked) {
      openKeyDialog(handleSaveSettings);
      return;
    }
    if (state.busy) return;
    const repoText = $('setting-repos').value;
    const repos = repoText.split(/[\s,;]+/).map((part) => part.trim()).filter(Boolean);
    const payload = {
      watch_repos: repos,
      brief_repo: $('setting-brief').value.trim(),
      model: $('setting-model').value.trim() || 'openrouter/free',
      auto_apply: Boolean($('setting-auto').checked),
    };
    setBusy('save');
    try {
      const response = await request('/api/settings', { method: 'POST', body: payload });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      render(true);
      toast('Watchlist saved.', 'ok');
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(true);
    }
  }

  async function handleUnlock(event) {
    if (event) event.preventDefault();
    if (state.busy) return;
    const input = $('key-input');
    const error = $('key-error');
    const key = (input && input.value ? input.value : '').trim();
    if (!key) {
      if (error) {
        error.textContent = 'Paste your operator key first.';
        error.classList.remove('hidden');
      }
      return;
    }
    setBusy('unlock');
    let next = null;
    try {
      const response = await fetch('/api/state', {
        headers: { Accept: 'application/json', 'X-Tinsel-Key': key },
        cache: 'no-store',
      });
      let data = null;
      try { data = await response.json(); } catch (parseError) { data = null; }
      if (!response.ok || !data || !data.operator || !data.operator.authenticated) {
        throw new Error('That key does not match this Sprite.');
      }
      state.key = key;
      localStorage.setItem('tinsel_key', key);
      state.data = data;
      state.unlocked = true;
      next = state.afterUnlock;
      state.afterUnlock = null;
      const dialog = $('key-dialog');
      if (dialog && dialog.open) dialog.close();
      setBusy(null);
      render(true);
      toast('Controls unlocked.', 'ok');
    } catch (unlockError) {
      if (error) {
        error.textContent = unlockError.message || 'Could not unlock controls.';
        error.classList.remove('hidden');
      }
    } finally {
      setBusy(null);
    }
    if (next) setTimeout(next, 0);
  }

  async function handleLock() {
    state.key = '';
    localStorage.removeItem('tinsel_key');
    state.unlocked = false;
    state.afterUnlock = null;
    state.selections.clear();
    try {
      await loadState({ silent: true });
      toast('Controls locked again.', 'ok');
    } catch (error) {
      toast('Could not refresh Tinsel.', 'error');
    }
  }

  function handleActionError(error) {
    const message = (error && error.message) || 'Something went wrong.';
    if (error && error.status === 401) {
      openKeyDialog();
      toast(message, 'warn');
      return;
    }
    if (error && ['github_not_connected', 'github_restricted', 'github_unavailable', 'gateway_unavailable'].includes(error.code)) {
      loadState({ silent: true }).catch(() => {});
      toast(message, 'warn');
      return;
    }
    if (error && error.code === 'no_repos') {
      const settings = $('settings');
      if (settings) settings.scrollIntoView({ behavior: 'smooth', block: 'start' });
      toast(message, 'warn');
      return;
    }
    toast(message, 'error');
  }

  // --------------------------------------------------------------- wiring
  function wireEvents() {
    document.querySelectorAll('[data-run-now]').forEach((button) => {
      button.addEventListener('click', handleRun);
    });

    const applyBtn = $('apply-btn');
    if (applyBtn) applyBtn.addEventListener('click', handleApply);

    const settingsForm = $('settings-form');
    if (settingsForm) settingsForm.addEventListener('submit', handleSaveSettings);

    const unlockBtn = $('unlock-btn');
    if (unlockBtn) {
      unlockBtn.addEventListener('click', () => {
        if (state.unlocked) handleLock();
        else openKeyDialog();
      });
    }

    const unlockInline = $('unlock-inline');
    if (unlockInline) unlockInline.addEventListener('click', () => openKeyDialog());

    const actionList = $('action-list');
    if (actionList) {
      actionList.addEventListener('change', (event) => {
        const target = event.target;
        if (!target || !target.dataset || !target.dataset.actionId) return;
        state.selections.set(Number(target.dataset.actionId), Boolean(target.checked));
        const latest = state.data && state.data.latest_run;
        const pending = latest && Array.isArray(latest.actions)
          ? latest.actions.filter((action) => action.status === 'pending')
          : [];
        updateActionFooter(pending);
      });
    }

    const keyForm = $('key-form');
    if (keyForm) keyForm.addEventListener('submit', handleUnlock);
    const keyCancel = $('key-cancel');
    if (keyCancel) keyCancel.addEventListener('click', closeKeyDialog);
    const keyCancelX = $('key-cancel-x');
    if (keyCancelX) keyCancelX.addEventListener('click', closeKeyDialog);
    const dialog = $('key-dialog');
    if (dialog) {
      dialog.addEventListener('cancel', () => { state.afterUnlock = null; });
      dialog.addEventListener('click', (event) => {
        if (event.target === dialog) closeKeyDialog();
      });
    }
  }

  function start() {
    wireEvents();
    loadState().catch(() => {});
    setInterval(() => {
      if (document.visibilityState !== 'visible' || state.busy) return;
      const dialog = $('key-dialog');
      if (dialog && dialog.open) return;
      loadState({ silent: true }).catch(() => {});
    }, 30000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
