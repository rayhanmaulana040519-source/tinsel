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
    sweater: localStorage.getItem('tinsel_sweater') === '1',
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
    if (diff < 0) {
      const ahead = Math.abs(diff);
      if (ahead < 60 * 1000) return 'in a moment';
      if (ahead < 60 * 60 * 1000) return 'in ' + Math.ceil(ahead / 60000) + 'm';
      if (ahead < 24 * 60 * 60 * 1000) {
        const hours = Math.floor(ahead / 3600000);
        const minutes = Math.floor((ahead % 3600000) / 60000);
        return 'in ' + hours + 'h' + (minutes ? ' ' + minutes + 'm' : '');
      }
      return 'in ' + Math.ceil(ahead / 86400000) + 'd';
    }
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
    renderRepoPanel();
    renderSnoozePanel();
    renderActions();
    renderAsks();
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
    const schedule = data.schedule || {};
    const scheduleEl = $('schedule-state');
    if (scheduleEl) {
      if (schedule.enabled) {
        const hh = String(schedule.hour || 0).padStart(2, '0') + ':' + String(schedule.minute || 0).padStart(2, '0');
        scheduleEl.textContent = hh + ' ' + (schedule.timezone || 'UTC');
        scheduleEl.title = schedule.next_wake ? 'Next wake: ' + fullDate(schedule.next_wake) : '';
      } else {
        scheduleEl.textContent = 'Not scheduled';
        scheduleEl.title = 'Deploy with automation enabled to wake Tinsel every morning.';
      }
    }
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

    const publishedBox = $('brief-published');
    if (publishedBox) {
      clear(publishedBox);
      const list = Array.isArray(latest.published) ? latest.published : [];
      if (list.length) {
        publishedBox.appendChild(create('span', 'published-list-label', 'Morning brief'));
        list.forEach((entry) => {
          const status = entry.status || 'failed';
          const label = (status === 'created' ? 'Published' : status === 'updated' ? 'Updated' : status === 'unchanged' ? 'Unchanged' : 'Failed')
            + ' → ' + (entry.repo || 'repo') + (entry.number ? '#' + entry.number : '');
          const url = safeUrl(entry.html_url);
          let chip;
          if (url && status !== 'failed') {
            chip = create('a', 'published-chip', label + ' ↗');
            chip.href = url;
            chip.target = '_blank';
            chip.rel = 'noopener noreferrer';
          } else {
            chip = create('span', 'published-chip' + (status === 'failed' ? ' failed' : ''), label);
            if (entry.error) chip.title = entry.error;
          }
          publishedBox.appendChild(chip);
        });
        show(publishedBox, true);
      } else {
        show(publishedBox, false);
      }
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
      const schedule = state.data.schedule || {};
      if (schedule.enabled && schedule.next_wake) {
        const wakeChip = create('span', 'meta-chip mint', 'Next brief ' + relativeTime(schedule.next_wake));
        wakeChip.title = 'Next wake: ' + fullDate(schedule.next_wake) + ' (' + (schedule.timezone || 'UTC') + ')';
        meta.appendChild(wakeChip);
      }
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

    const tools = create('div', 'item-tools');
    const select = create('select', 'snooze-select');
    select.setAttribute('aria-label', 'Snooze duration for ' + (item.repo || 'repo') + '#' + item.number);
    [['1', '1 day'], ['3', '3 days'], ['7', '7 days']].forEach(([value, label]) => {
      const option = create('option', '', label);
      option.value = value;
      if (value === '3') option.selected = true;
      select.appendChild(option);
    });
    const snoozeBtn = create('button', 'mini-btn js-snooze', 'Snooze');
    snoozeBtn.type = 'button';
    snoozeBtn.dataset.itemAction = 'snooze';
    snoozeBtn.dataset.repo = item.repo || '';
    snoozeBtn.dataset.number = String(item.number);
    const muteBtn = create('button', 'mini-btn danger js-mute', 'Mute');
    muteBtn.type = 'button';
    muteBtn.dataset.itemAction = 'mute';
    muteBtn.dataset.repo = item.repo || '';
    muteBtn.dataset.number = String(item.number);
    tools.appendChild(select);
    tools.appendChild(snoozeBtn);
    tools.appendChild(muteBtn);
    card.appendChild(tools);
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

  function renderRepoPanel() {
    const container = $('repo-list');
    const health = $('repo-connector-health');
    if (!container) return;
    clear(container);
    if (health) clear(health);
    const data = state.data;
    const settings = data.settings || {};
    const repos = settings.watch_repos || [];
    const configs = settings.repo_configs || {};
    const latest = data.latest_run;
    const stats = latest && Array.isArray(latest.repo_stats) ? latest.repo_stats : [];
    const connectors = data.connectors || {};

    if (health) {
      ['github', 'openrouter'].forEach((provider) => {
        const connector = connectors[provider];
        if (!connector) return;
        const status = connector.status || 'missing';
        const chip = create('span', 'meta-chip ' + (status === 'connected' ? 'mint' : ''));
        const dot = create('span', 'connector-dot ' + status);
        dot.style.width = '7px';
        dot.style.height = '7px';
        chip.appendChild(dot);
        chip.appendChild(document.createTextNode('' + (connector.display_name || provider) + ' · ' + status));
        health.appendChild(chip);
      });
    }

    if (!repos.length) {
      container.appendChild(buildEmpty('No repos watched yet. Unlock controls and add up to four in Tinsel’s beat below.', true));
      return;
    }

    repos.forEach((repo) => {
      const cached = configs[repo] && typeof configs[repo] === 'object' ? configs[repo] : {};
      const priority = String(cached.priority || 'normal').toLowerCase();
      const focus = Array.isArray(cached.labels) ? cached.labels : [];
      const muted = Array.isArray(cached.muted_issues) ? cached.muted_issues : [];
      const destination = cached.brief_repo || settings.brief_repo || repo;
      const stat = stats.find((entry) => entry && entry.repo === repo);
      const card = create('article', 'repo-card' + (stat && stat.status === 'error' ? ' error' : ''));
      const head = create('div', 'repo-card-head');
      head.appendChild(create('span', 'repo-name', repo));
      head.appendChild(create('span', 'priority-badge ' + priority, priority + ' priority'));
      card.appendChild(head);

      let healthText = '';
      let healthClass = 'repo-health';
      if (!stat) {
        healthText = 'Not checked yet — run Tinsel to see this repo’s health.';
        healthClass += ' idle';
      } else if (stat.status === 'error') {
        healthText = 'Last run error: ' + (stat.error || 'could not read this repo');
        healthClass += ' error';
      } else {
        healthText = (stat.open_items || 0) + ' open · ' + (stat.considered || 0) + ' in the latest brief';
        const extras = [];
        if (stat.muted_filtered) extras.push(stat.muted_filtered + ' muted');
        if (stat.snoozed_filtered) extras.push(stat.snoozed_filtered + ' snoozed');
        if (stat.label_filtered) extras.push(stat.label_filtered + ' outside focus');
        if (extras.length) healthText += ' (' + extras.join(', ') + ')';
      }
      card.appendChild(create('div', healthClass, healthText));

      const destLine = create('div', 'repo-meta-line');
      destLine.appendChild(document.createTextNode('Brief destination: '));
      destLine.appendChild(create('strong', '', destination));
      card.appendChild(destLine);

      const focusLine = create('div', 'repo-meta-line');
      focusLine.textContent = 'Focus labels: ' + (focus.length ? focus.join(', ') : 'all open items')
        + ' · Muted: ' + (muted.length ? muted.map((n) => '#' + n).join(', ') : 'none');
      card.appendChild(focusLine);
      container.appendChild(card);
    });
  }

  function renderSnoozePanel() {
    const panel = $('snooze-panel');
    const list = $('snooze-list');
    if (!panel || !list) return;
    clear(list);
    const snoozes = Array.isArray(state.data.snoozes) ? state.data.snoozes : [];
    const configs = (state.data.settings && state.data.settings.repo_configs) || {};
    const mutedEntries = [];
    Object.keys(configs).forEach((repo) => {
      const muted = configs[repo] && Array.isArray(configs[repo].muted_issues) ? configs[repo].muted_issues : [];
      muted.forEach((number) => mutedEntries.push({ repo, number }));
    });
    if (!snoozes.length && !mutedEntries.length) {
      panel.classList.add('hidden');
      return;
    }
    panel.classList.remove('hidden');
    snoozes.forEach((snooze) => {
      const row = create('div', 'snooze-row');
      const main = create('div', 'snooze-row-main');
      main.appendChild(create('span', 'ref-chip', snooze.repo + '#' + snooze.number));
      main.appendChild(create('span', 'snooze-row-note', 'Snoozed until ' + fullDate(snooze.until)));
      row.appendChild(main);
      const button = create('button', 'mini-btn', 'Wake now');
      button.type = 'button';
      button.dataset.snoozeWake = '1';
      button.dataset.repo = snooze.repo;
      button.dataset.number = String(snooze.number);
      row.appendChild(button);
      list.appendChild(row);
    });
    mutedEntries.forEach((entry) => {
      const row = create('div', 'snooze-row');
      const main = create('div', 'snooze-row-main');
      main.appendChild(create('span', 'ref-chip', entry.repo + '#' + entry.number));
      main.appendChild(create('span', 'snooze-row-note', 'Muted — hidden from briefs and Ask Tinsel until unmuted.'));
      row.appendChild(main);
      const button = create('button', 'mini-btn', 'Unmute');
      button.type = 'button';
      button.dataset.muteRemove = '1';
      button.dataset.repo = entry.repo;
      button.dataset.number = String(entry.number);
      row.appendChild(button);
      list.appendChild(row);
    });
  }

  function askStatusLabel(status) {
    if (status === 'pending') return 'awaits your okay';
    if (status === 'answered') return 'answered';
    if (status === 'done') return 'delivered';
    if (status === 'partial') return 'partly delivered';
    if (status === 'failed') return 'failed';
    if (status === 'dismissed') return 'dismissed';
    return status || 'planned';
  }

  function askStatusClass(status) {
    if (status === 'pending') return 'pending';
    if (status === 'done' || status === 'answered') return 'done';
    if (status === 'failed' || status === 'partial') return 'failed';
    return '';
  }

  function buildAskActionRow(action) {
    const row = create('div', 'ask-action');
    const head = create('div', 'ask-action-head');
    head.appendChild(create('span', 'action-type ' + (action.type || 'label'), actionTypeLabel(action.type)));
    const target = (action.repo || 'repo') + (action.number ? '#' + action.number : ' · new issue');
    head.appendChild(create('span', 'ref-chip', target));
    head.appendChild(create('span', 'status-pill ' + (action.status || 'pending'), action.status || 'pending'));
    row.appendChild(head);
    if (action.reason) row.appendChild(create('p', 'action-reason', action.reason));
    const preview = actionPreviewText(action);
    if (preview) row.appendChild(create('pre', 'action-preview', preview));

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
      row.appendChild(result);
    } else if (action.status === 'failed') {
      const message = (action.result && action.result.message) || 'GitHub did not accept this action.';
      row.appendChild(create('div', 'action-result error', 'Failed: ' + message));
    } else if (action.status === 'cancelled') {
      row.appendChild(create('div', 'action-result', 'Cancelled — nothing was sent.'));
    }
    return row;
  }

  function renderAsks() {
    const container = $('ask-list');
    if (!container) return;
    clear(container);
    const asks = Array.isArray(state.data.asks) ? state.data.asks : [];
    if (!asks.length) {
      container.appendChild(buildEmpty('No requests yet. Ask Tinsel to label an issue, nudge a stale one, or open a planning issue.', true));
      return;
    }
    asks.forEach((ask) => {
      const status = ask.status || 'pending';
      const item = create('article', 'ask-item ' + status);
      const head = create('div', 'ask-head');
      head.appendChild(create('span', 'status-pill ' + askStatusClass(status), askStatusLabel(status)));
      head.appendChild(create('span', 'stack-meta', relativeTime(ask.created_at)));
      head.appendChild(create('span', 'ask-id', 'ASK #' + ask.id));
      item.appendChild(head);
      item.appendChild(create('p', 'ask-prompt', ask.prompt || ''));
      item.appendChild(create('p', 'ask-reply', ask.reply || ''));

      const warnings = Array.isArray(ask.warnings) ? ask.warnings : [];
      if (warnings.length) {
        const list = create('ul', 'warnings');
        warnings.forEach((warning) => list.appendChild(create('li', '', warning)));
        item.appendChild(list);
      }

      const actions = Array.isArray(ask.actions) ? ask.actions : [];
      if (actions.length) {
        const actionList = create('div', 'ask-action-list');
        actions.forEach((action) => actionList.appendChild(buildAskActionRow(action)));
        item.appendChild(actionList);
      }

      const footer = create('div', 'ask-item-footer');
      if (status === 'pending') {
        footer.appendChild(create('span', 'muted small', 'Review the preview. Nothing is sent to GitHub until you approve.'));
        const buttons = create('div', 'ask-buttons');
        const approve = create('button', 'btn btn-primary btn-small', 'Approve & run');
        approve.type = 'button';
        approve.dataset.askApply = String(ask.id);
        const dismiss = create('button', 'btn btn-quiet btn-small', 'Dismiss');
        dismiss.type = 'button';
        dismiss.dataset.askDismiss = String(ask.id);
        buttons.appendChild(approve);
        buttons.appendChild(dismiss);
        footer.appendChild(buttons);
      } else {
        const note = status === 'answered' ? 'No GitHub action was needed.'
          : status === 'dismissed' ? 'Dismissed without sending anything.'
            : 'Result recorded in Tinsel’s memory.';
        footer.appendChild(create('span', 'muted small', note));
      }
      item.appendChild(footer);
      container.appendChild(item);
    });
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
      const published = Array.isArray(run.published) ? run.published : [];
      if (published.length) {
        const line = create('div', 'published-list');
        published.forEach((entry) => {
          const status = entry.status || 'failed';
          const label = 'Morning brief → ' + (entry.repo || 'repo') + (entry.number ? '#' + entry.number : '') + ' (' + status + ')';
          const url = safeUrl(entry.html_url);
          if (url && status !== 'failed') {
            const chip = create('a', 'published-chip', label + ' ↗');
            chip.href = url;
            chip.target = '_blank';
            chip.rel = 'noopener noreferrer';
            line.appendChild(chip);
          } else {
            const chip = create('span', 'published-chip' + (status === 'failed' ? ' failed' : ''), label);
            if (entry.error) chip.title = entry.error;
            line.appendChild(chip);
          }
        });
        row.appendChild(line);
      }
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

  function renderScheduleNote() {
    const node = $('settings-schedule');
    if (!node) return;
    const schedule = state.data.schedule || {};
    if (schedule.enabled) {
      const hh = String(schedule.hour || 0).padStart(2, '0') + ':' + String(schedule.minute || 0).padStart(2, '0');
      node.className = 'schedule-note field-wide';
      node.textContent = 'Morning automation: daily at ' + hh + ' ' + (schedule.timezone || 'UTC')
        + ' via Sprites 2 automation “' + (schedule.automation || 'morning-brief') + '”. Next wake: '
        + (schedule.next_wake ? fullDate(schedule.next_wake) : 'scheduled by Sprites')
        + '. Change it by re-running deploy.py with --brief-hour / --brief-tz.';
    } else {
      node.className = 'schedule-note off field-wide';
      node.textContent = 'Morning automation is not configured. Re-run deploy.py (without --no-automation) to create the daily Sprites 2 automation.';
    }
  }

  function buildMutedChip(repo, number) {
    const chip = create('span', 'muted-chip', '#' + number);
    const button = create('button', '', 'Unmute');
    button.type = 'button';
    button.dataset.muteRemove = '1';
    button.dataset.repo = repo;
    button.dataset.number = String(number);
    chip.appendChild(button);
    return chip;
  }

  function buildWatchRow(repo, config) {
    config = config || {};
    const row = create('div', 'watch-row');
    row.dataset.repoRow = '1';
    const fields = create('div', 'watch-row-fields');

    const repoField = create('label', 'field');
    repoField.appendChild(create('span', '', 'Repo'));
    const repoInput = create('input');
    repoInput.type = 'text';
    repoInput.className = 'watch-repo';
    repoInput.placeholder = 'owner/repo';
    repoInput.value = repo || '';
    repoInput.spellcheck = false;
    repoInput.autocomplete = 'off';
    repoField.appendChild(repoInput);
    fields.appendChild(repoField);

    const priorityField = create('label', 'field');
    priorityField.appendChild(create('span', '', 'Priority'));
    const prioritySelect = create('select');
    prioritySelect.className = 'watch-priority';
    [['high', 'High'], ['normal', 'Normal'], ['low', 'Low']].forEach(([value, label]) => {
      const option = create('option', '', label);
      option.value = value;
      if (value === (config.priority || 'normal')) option.selected = true;
      prioritySelect.appendChild(option);
    });
    priorityField.appendChild(prioritySelect);
    fields.appendChild(priorityField);

    const labelsField = create('label', 'field');
    labelsField.appendChild(create('span', '', 'Focus labels'));
    const labelsInput = create('input');
    labelsInput.type = 'text';
    labelsInput.className = 'watch-labels';
    labelsInput.placeholder = 'bug, security';
    labelsInput.value = Array.isArray(config.labels) ? config.labels.join(', ') : '';
    labelsInput.spellcheck = false;
    labelsInput.autocomplete = 'off';
    labelsField.appendChild(labelsInput);
    fields.appendChild(labelsField);

    const briefField = create('label', 'field');
    briefField.appendChild(create('span', '', 'Brief destination'));
    const briefInput = create('input');
    briefInput.type = 'text';
    briefInput.className = 'watch-brief';
    briefInput.placeholder = 'default / same repo';
    briefInput.value = config.brief_repo || '';
    briefInput.spellcheck = false;
    briefInput.autocomplete = 'off';
    briefField.appendChild(briefInput);
    fields.appendChild(briefField);

    const remove = create('button', 'mini-btn danger remove-row', 'Remove');
    remove.type = 'button';
    remove.dataset.removeRow = '1';
    fields.appendChild(remove);
    row.appendChild(fields);

    const muted = Array.isArray(config.muted_issues) ? config.muted_issues : [];
    if (muted.length) {
      const mutedWrap = create('div', 'watch-row-muted');
      mutedWrap.appendChild(create('span', '', 'Muted:'));
      muted.forEach((number) => mutedWrap.appendChild(buildMutedChip(repo || '?', number)));
      row.appendChild(mutedWrap);
    }
    return row;
  }

  function renderSettings(force) {
    const form = $('settings-form');
    const fieldset = $('settings-fieldset');
    const save = $('save-settings');
    const inline = $('unlock-inline');
    const hint = $('settings-hint');
    const rowsWrap = $('watchlist-rows');
    const addBtn = $('add-repo-btn');
    if (!form || !fieldset || !save) return;
    const settings = state.data.settings || {};
    const editing = form.contains(document.activeElement);
    if (force || !editing) {
      $('setting-brief').value = settings.brief_repo || '';
      $('setting-model').value = settings.model || 'openrouter/free';
      $('setting-auto').checked = Boolean(settings.auto_apply);
      if (rowsWrap) {
        clear(rowsWrap);
        const repos = Array.isArray(settings.watch_repos) ? settings.watch_repos : [];
        const configs = settings.repo_configs || {};
        repos.forEach((repo) => {
          const config = configs[repo] && typeof configs[repo] === 'object' ? configs[repo] : {};
          rowsWrap.appendChild(buildWatchRow(repo, config));
        });
        if (!repos.length) rowsWrap.appendChild(buildWatchRow('', {}));
      }
    }
    renderScheduleNote();
    fieldset.disabled = !state.unlocked || Boolean(state.busy);
    save.disabled = !state.unlocked || Boolean(state.busy);
    if (addBtn) addBtn.disabled = !state.unlocked || Boolean(state.busy);
    if (inline) {
      inline.classList.toggle('hidden', state.unlocked || !(state.data.operator && state.data.operator.required));
    }
    if (hint) {
      hint.textContent = state.unlocked
        ? 'Watched repos, focus labels, destinations and actions are limited to the allowlist above. Changes apply to the next run.'
        : 'Unlock controls to edit Tinsel’s watchlist.';
    }
  }

  function collectWatchRows() {
    const wrap = $('watchlist-rows');
    const repos = [];
    const configs = {};
    if (!wrap) return { watch_repos: repos, repo_configs: configs };
    Array.from(wrap.querySelectorAll('[data-repo-row]')).forEach((row) => {
      const repoInput = row.querySelector('.watch-repo');
      const repo = (repoInput && repoInput.value ? repoInput.value : '').trim();
      if (!repo) return;
      const prioritySelect = row.querySelector('.watch-priority');
      const labelsInput = row.querySelector('.watch-labels');
      const briefInput = row.querySelector('.watch-brief');
      const labels = (labelsInput && labelsInput.value ? labelsInput.value : '')
        .split(',').map((part) => part.trim()).filter(Boolean);
      const muted = [];
      row.querySelectorAll('.muted-chip button[data-number]').forEach((button) => {
        const value = Number(button.dataset.number);
        if (Number.isFinite(value)) muted.push(value);
      });
      repos.push(repo);
      configs[repo] = {
        priority: prioritySelect ? prioritySelect.value : 'normal',
        labels,
        brief_repo: briefInput ? briefInput.value.trim() : '',
        muted_issues: muted,
      };
    });
    return { watch_repos: repos, repo_configs: configs };
  }

  function addWatchRow() {
    const wrap = $('watchlist-rows');
    if (!wrap) return;
    if (wrap.querySelectorAll('[data-repo-row]').length >= 4) {
      toast('Tinsel watches up to four repos in this version.', 'warn');
      return;
    }
    const row = buildWatchRow('', { priority: 'normal', labels: [], muted_issues: [], brief_repo: '' });
    wrap.appendChild(row);
    const input = row.querySelector('.watch-repo');
    if (input) input.focus();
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

    const askBtn = $('ask-btn');
    if (askBtn) {
      askBtn.disabled = busy;
      askBtn.textContent = state.busy === 'ask' ? 'Planning with OpenRouter…' : 'Plan it';
    }

    const addRepo = $('add-repo-btn');
    if (addRepo) addRepo.disabled = busy || !state.unlocked;

    document.querySelectorAll('[data-ask-apply], [data-ask-dismiss], [data-item-action], [data-snooze-wake], [data-mute-remove], [data-remove-row]').forEach((button) => {
      if (button.tagName === 'BUTTON') button.disabled = busy;
    });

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
    const collected = collectWatchRows();
    if (collected.watch_repos.length > 4) {
      toast('Tinsel watches up to four repos in this version.', 'warn');
      return;
    }
    const payload = {
      watch_repos: collected.watch_repos,
      repo_configs: collected.repo_configs,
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

  async function handleAsk() {
    if (!state.unlocked) {
      openKeyDialog(handleAsk);
      return;
    }
    if (state.busy) return;
    const input = $('ask-input');
    const prompt = (input && input.value ? input.value : '').trim();
    if (!prompt) {
      toast('Tell Tinsel what you would like it to do first.', 'warn');
      if (input) input.focus();
      return;
    }
    setBusy('ask');
    try {
      const response = await request('/api/ask', { method: 'POST', body: { prompt } });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      if (input) input.value = '';
      render(true);
      const ask = response.ask || {};
      if (ask.status === 'pending') toast('Plan ready — review the preview and approve it below.', 'ok');
      else toast('Tinsel answered — check the request below.', 'ok');
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleAskApply(askId) {
    if (!state.unlocked) {
      openKeyDialog(() => handleAskApply(askId));
      return;
    }
    if (state.busy) return;
    setBusy('ask-apply');
    try {
      const response = await request('/api/ask/apply', { method: 'POST', body: { ask_id: Number(askId) } });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      render(true);
      const actions = (response.ask && response.ask.actions) || [];
      const done = actions.filter((action) => action.status === 'done').length;
      const failed = actions.filter((action) => action.status === 'failed').length;
      if (failed) {
        toast('Tinsel ran ' + done + ' action' + (done === 1 ? '' : 's') + '; ' + failed + ' failed. Check the request below.', 'warn');
      } else {
        toast('Tinsel ran ' + done + ' action' + (done === 1 ? '' : 's') + ' and remembered the result.', 'ok');
      }
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleAskDismiss(askId) {
    if (!state.unlocked) {
      openKeyDialog(() => handleAskDismiss(askId));
      return;
    }
    if (state.busy) return;
    setBusy('ask-dismiss');
    try {
      const response = await request('/api/ask/dismiss', { method: 'POST', body: { ask_id: Number(askId) } });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      render(true);
      toast('Request dismissed — nothing was sent to GitHub.', 'ok');
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleSnooze(repo, number, days) {
    if (!state.unlocked) {
      openKeyDialog(() => handleSnooze(repo, number, days));
      return;
    }
    if (state.busy) return;
    setBusy('item');
    try {
      const response = await request('/api/snooze', {
        method: 'POST',
        body: { repo, number: Number(number), days: Number(days) },
      });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      render(true);
      toast('Snoozed ' + repo + '#' + number + ' for ' + days + ' day' + (Number(days) === 1 ? '' : 's') + '.', 'ok');
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleWake(repo, number) {
    if (!state.unlocked) {
      openKeyDialog(() => handleWake(repo, number));
      return;
    }
    if (state.busy) return;
    setBusy('item');
    try {
      const response = await request('/api/snooze', {
        method: 'POST',
        body: { repo, number: Number(number), remove: true },
      });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      render(true);
      toast('Woke ' + repo + '#' + number + '.', 'ok');
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  async function handleMute(repo, number, muted) {
    if (!state.unlocked) {
      openKeyDialog(() => handleMute(repo, number, muted));
      return;
    }
    if (state.busy) return;
    setBusy('item');
    try {
      const response = await request('/api/mute', {
        method: 'POST',
        body: { repo, number: Number(number), muted: Boolean(muted) },
      });
      state.data = response.state;
      state.unlocked = Boolean(response.state && response.state.operator && response.state.operator.authenticated);
      render(true);
      toast((muted ? 'Muted ' : 'Unmuted ') + repo + '#' + number + '.', 'ok');
    } catch (error) {
      handleActionError(error);
    } finally {
      setBusy(null);
      if (state.data) render(false);
    }
  }

  // --------------------------------------------------------- sweater + share
  const HERO_DEFAULT = {
    eyebrow: 'PERSONAL AGENT · FLY.IO HACK-MAS 2026',
    titleEm: 'Nice List.',
    lede: 'Tinsel is a personal GitHub chief-of-staff that lives on a Fly.io Sprite. It reads your open issues and pull requests through a Sprites connector, asks OpenRouter what matters, and waits for your okay before touching GitHub.',
  };
  const HERO_SWEATER = {
    eyebrow: 'UGLY SWEATER MODE · FLY.IO HACK-MAS 2026',
    titleEm: 'Nice List! 🎄',
    lede: 'Ho ho ho! Tinsel is your gloriously overdressed GitHub elf. It still keeps every provider key in the Fly.io gateway, reads your repos through Sprites connectors, and waits for your okay before touching GitHub — now with extra tinsel.',
  };

  function populateSweaterSnow() {
    const layer = $('sweater-snow');
    if (!layer) return;
    clear(layer);
    if (!state.sweater) return;
    const glyphs = ['❄', '✦', '★', '●', '❄', '✦'];
    const colors = ['#fff7d6', '#ffd34e', '#ff8a8a', '#8ff0bd'];
    for (let i = 0; i < 26; i += 1) {
      const span = create('span', '', glyphs[i % glyphs.length]);
      span.style.left = ((i * 37) % 100) + '%';
      span.style.animationDuration = (7 + (i % 7) * 1.4) + 's';
      span.style.animationDelay = (-(i % 9) * 1.3) + 's';
      span.style.fontSize = (12 + (i % 5) * 5) + 'px';
      span.style.color = colors[i % colors.length];
      layer.appendChild(span);
    }
  }

  function applySweaterMode(enabled, announce) {
    state.sweater = Boolean(enabled);
    document.body.classList.toggle('sweater-mode', state.sweater);
    try { localStorage.setItem('tinsel_sweater', state.sweater ? '1' : '0'); } catch (error) { /* private mode */ }
    const button = $('sweater-btn');
    if (button) {
      button.setAttribute('aria-pressed', String(state.sweater));
      button.textContent = state.sweater ? 'Sweater: ON' : 'Ugly Sweater';
    }
    const copy = state.sweater ? HERO_SWEATER : HERO_DEFAULT;
    setText('hero-eyebrow', copy.eyebrow);
    setText('hero-title-em', copy.titleEm);
    setText('hero-lede', copy.lede);
    populateSweaterSnow();
    if (announce) {
      toast(state.sweater ? 'Ugly Sweater Mode engaged. Ho ho ho!' : 'Back to the cosy theme.', 'ok');
    }
  }

  function roundRectPath(ctx, x, y, width, height, radius) {
    const r = Math.min(radius, width / 2, height / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + width - r, y);
    ctx.quadraticCurveTo(x + width, y, x + width, y + r);
    ctx.lineTo(x + width, y + height - r);
    ctx.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
    ctx.lineTo(x + r, y + height);
    ctx.quadraticCurveTo(x, y + height, x, y + height - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function canvasWrapText(ctx, text, x, y, maxWidth, lineHeight, maxLines) {
    const words = String(text || '').split(/\s+/).filter(Boolean);
    const lines = [];
    let line = '';
    for (const word of words) {
      const candidate = line ? line + ' ' + word : word;
      if (ctx.measureText(candidate).width <= maxWidth) {
        line = candidate;
      } else {
        if (line) lines.push(line);
        line = word;
        if (lines.length >= maxLines) break;
      }
    }
    if (line && lines.length < maxLines) lines.push(line);
    let truncated = false;
    if (words.length && lines.length === maxLines) {
      const consumed = lines.join(' ').split(/\s+/).length;
      if (consumed < words.length) truncated = true;
    }
    lines.forEach((textLine, index) => {
      let output = textLine;
      if (truncated && index === lines.length - 1) {
        while (ctx.measureText(output + '…').width > maxWidth && output.length > 1) output = output.slice(0, -1);
        output += '…';
      }
      ctx.fillText(output, x, y + index * lineHeight);
    });
    return lines.length;
  }

  function drawShareCard() {
    const canvas = $('share-canvas');
    if (!canvas || !canvas.getContext) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width;
    const H = canvas.height;
    const data = state.data || {};
    const latest = data.latest_run || null;
    const stats = data.stats || {};
    const settings = data.settings || {};
    const sweater = state.sweater;
    const displaySerif = sweater ? '"Comic Sans MS", "Chalkboard SE", "Marker Felt", cursive' : 'Georgia, "Times New Roman", serif';
    const displaySans = 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif';
    const palette = sweater
      ? { bg1: '#8e1919', bg2: '#0c5c37', card: 'rgba(40,10,10,0.55)', stroke: '#ffd34e', title: '#fff3a8', accent: '#7dffb2', text: '#fff6cf', muted: '#ffe9c2', badge: '#ff3b3b' }
      : { bg1: '#071b16', bg2: '#123f33', card: 'rgba(5,22,17,0.62)', stroke: 'rgba(246,236,212,0.22)', title: '#fff4d8', accent: '#f9de9c', text: '#f7edd6', muted: '#aebfb4', badge: '#2f8f6b' };

    const gradient = ctx.createLinearGradient(0, 0, W, H);
    gradient.addColorStop(0, palette.bg1);
    gradient.addColorStop(0.55, sweater ? '#0c5c37' : '#0b2a22');
    gradient.addColorStop(1, palette.bg2);
    ctx.fillStyle = gradient;
    ctx.fillRect(0, 0, W, H);

    if (sweater) {
      ctx.save();
      ctx.globalAlpha = 0.2;
      ctx.strokeStyle = '#ffe36e';
      ctx.lineWidth = 10;
      for (let row = -20; row < H + 40; row += 54) {
        ctx.beginPath();
        for (let x = -20; x <= W + 20; x += 36) {
          const y = row + ((x / 36) % 2 === 0 ? 0 : 22);
          if (x === -20) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
      }
      ctx.restore();
      ctx.save();
      ctx.globalAlpha = 0.14;
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 4;
      for (let x = -H; x < W; x += 46) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x + H, H);
        ctx.stroke();
      }
      ctx.restore();
    } else {
      ctx.save();
      for (let i = 0; i < 46; i += 1) {
        const sx = (i * 197 + 53) % W;
        const sy = (i * 113 + 37) % H;
        ctx.globalAlpha = 0.24 + (i % 4) * 0.1;
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(sx, sy, 1.2 + (i % 3) * 0.8, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }

    // Fairy lights along the top.
    const bulbColors = ['#f2c25b', '#ef6a6a', '#8fe0b7'];
    ctx.lineWidth = 2;
    ctx.strokeStyle = 'rgba(255,255,255,0.22)';
    ctx.beginPath();
    ctx.moveTo(40, 28);
    ctx.quadraticCurveTo(W / 2, 58, W - 40, 28);
    ctx.stroke();
    for (let i = 0; i < 16; i += 1) {
      const t = i / 15;
      const lx = 40 + (W - 80) * t;
      const ly = 28 + Math.sin(Math.PI * t) * 26 + 6;
      ctx.fillStyle = bulbColors[i % 3];
      ctx.shadowColor = bulbColors[i % 3];
      ctx.shadowBlur = 16;
      ctx.beginPath();
      ctx.arc(lx, ly, 6, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.shadowBlur = 0;

    // Brand line.
    ctx.fillStyle = palette.accent;
    ctx.font = '800 20px ' + displaySans;
    ctx.fillText('✦ TINSEL', 70, 108);
    ctx.fillStyle = palette.muted;
    ctx.font = '600 15px ' + displaySans;
    ctx.fillText('PERSONAL AGENT ON FLY.IO SPRITES', 70, 134);

    // Mode / event badge.
    const badgeText = sweater ? 'UGLY SWEATER MODE' : 'FLY.IO HACK-MAS 2026';
    ctx.font = '800 16px ' + displaySans;
    const badgeWidth = ctx.measureText(badgeText).width + 34;
    roundRectPath(ctx, W - 70 - badgeWidth, 92, badgeWidth, 38, 19);
    ctx.fillStyle = palette.badge;
    ctx.fill();
    ctx.fillStyle = sweater ? '#5a1010' : '#fff6df';
    if (sweater) {
      roundRectPath(ctx, W - 70 - badgeWidth, 92, badgeWidth, 38, 19);
      ctx.fillStyle = '#ffd34e';
      ctx.fill();
      ctx.fillStyle = '#5a1010';
    }
    ctx.fillText(badgeText, W - 70 - badgeWidth + 17, 117);

    // Headline.
    ctx.fillStyle = palette.title;
    ctx.font = '700 46px ' + displaySerif;
    const headline = latest && latest.headline ? latest.headline : 'Your repos made the Nice List.';
    canvasWrapText(ctx, headline, 70, 220, W - 140, 52, 2);

    // Left card: top nice item or latest summary.
    const leftX = 70;
    const leftY = 328;
    const leftW = 640;
    const leftH = 200;
    roundRectPath(ctx, leftX, leftY, leftW, leftH, 24);
    ctx.fillStyle = palette.card;
    ctx.fill();
    ctx.strokeStyle = palette.stroke;
    ctx.lineWidth = sweater ? 4 : 2;
    ctx.stroke();

    const topItem = latest && Array.isArray(latest.nice) && latest.nice.length ? latest.nice[0] : null;
    ctx.fillStyle = palette.accent;
    ctx.font = '800 16px ' + displaySans;
    ctx.fillText(topItem ? 'TOP OF THE NICE LIST' : 'LATEST BRIEF', leftX + 28, leftY + 42);
    if (topItem) {
      ctx.fillStyle = palette.muted;
      ctx.font = '600 18px ui-monospace, Menlo, monospace';
      ctx.fillText((topItem.repo || 'repo') + '#' + topItem.number + ' · ' + String(topItem.kind || 'issue').toUpperCase(), leftX + 28, leftY + 76);
      ctx.fillStyle = palette.text;
      ctx.font = '700 27px ' + displaySerif;
      canvasWrapText(ctx, topItem.title || 'Untitled', leftX + 28, leftY + 116, leftW - 56, 34, 2);
      ctx.fillStyle = palette.muted;
      ctx.font = '500 17px ' + displaySans;
      canvasWrapText(ctx, topItem.next_step || '', leftX + 28, leftY + 176, leftW - 56, 22, 1);
    } else {
      ctx.fillStyle = palette.text;
      ctx.font = '600 24px ' + displaySerif;
      canvasWrapText(ctx, latest && latest.summary ? latest.summary : 'Run Tinsel to turn open issues and pull requests into a Nice List and Naughty List.', leftX + 28, leftY + 94, leftW - 56, 33, 3);
    }

    // Right card: stats.
    const rightX = 750;
    const rightW = W - rightX - 70;
    roundRectPath(ctx, rightX, leftY, rightW, leftH, 24);
    ctx.fillStyle = palette.card;
    ctx.fill();
    ctx.strokeStyle = palette.stroke;
    ctx.lineWidth = sweater ? 4 : 2;
    ctx.stroke();
    const rows = [
      [String(stats.runs || 0), 'briefs remembered'],
      [String(stats.actions_delivered || 0), 'actions delivered'],
      [String((settings.watch_repos || []).length), 'repos watched'],
    ];
    rows.forEach(([value, label], index) => {
      const ry = leftY + 46 + index * 52;
      ctx.fillStyle = palette.accent;
      ctx.font = '700 32px ' + displaySerif;
      ctx.fillText(value, rightX + 28, ry);
      ctx.fillStyle = palette.muted;
      ctx.font = '600 16px ' + displaySans;
      ctx.fillText(label, rightX + 98, ry - 2);
    });

    // Footer.
    ctx.strokeStyle = palette.stroke;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(70, 566);
    ctx.lineTo(W - 70, 566);
    ctx.stroke();
    ctx.fillStyle = palette.muted;
    ctx.font = '600 16px ' + displaySans;
    ctx.fillText('GitHub + OpenRouter through Sprites connectors · no provider keys in the Sprite', 70, 596);
    ctx.fillStyle = palette.accent;
    ctx.font = '800 16px ' + displaySans;
    const hostText = location.host || 'tinsel';
    const hostWidth = ctx.measureText(hostText).width;
    ctx.fillText(hostText, W - 70 - hostWidth, 596);

    const download = $('share-download');
    if (download) {
      try {
        download.href = canvas.toDataURL('image/png');
        download.download = sweater ? 'tinsel-ugly-sweater-card.png' : 'tinsel-share-card.png';
      } catch (error) {
        download.href = '#';
      }
    }
  }

  function openShareDialog() {
    const dialog = $('share-dialog');
    if (!dialog) return;
    drawShareCard();
    if (!dialog.open) {
      if (typeof dialog.showModal === 'function') dialog.showModal();
      else dialog.setAttribute('open', '');
    }
  }

  function closeShareDialog() {
    const dialog = $('share-dialog');
    if (!dialog) return;
    if (dialog.open) dialog.close();
    else dialog.removeAttribute('open');
  }

  function handleActionError(error) {
    const message = (error && error.message) || 'Something went wrong.';
    if (error && error.status === 401) {
      openKeyDialog();
      toast(message, 'warn');
      return;
    }
    if (error && ['github_not_connected', 'github_restricted', 'github_unavailable', 'gateway_unavailable', 'openrouter_not_connected', 'ask_not_found'].includes(error.code)) {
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

    const sweaterBtn = $('sweater-btn');
    if (sweaterBtn) {
      sweaterBtn.addEventListener('click', () => applySweaterMode(!state.sweater, true));
    }

    const shareBtn = $('share-btn');
    if (shareBtn) shareBtn.addEventListener('click', openShareDialog);
    const shareClose = $('share-close');
    if (shareClose) shareClose.addEventListener('click', closeShareDialog);
    const shareCloseX = $('share-close-x');
    if (shareCloseX) shareCloseX.addEventListener('click', closeShareDialog);
    const shareDialog = $('share-dialog');
    if (shareDialog) {
      shareDialog.addEventListener('click', (event) => {
        if (event.target === shareDialog) closeShareDialog();
      });
    }

    const askBtn = $('ask-btn');
    if (askBtn) askBtn.addEventListener('click', handleAsk);
    const askInput = $('ask-input');
    if (askInput) {
      askInput.addEventListener('keydown', (event) => {
        if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
          event.preventDefault();
          handleAsk();
        }
      });
    }
    document.querySelectorAll('[data-ask-suggestion]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const input = $('ask-input');
        if (input) {
          input.value = chip.dataset.askSuggestion || '';
          input.focus();
        }
      });
    });
    const askList = $('ask-list');
    if (askList) {
      askList.addEventListener('click', (event) => {
        const target = event.target;
        if (!target || !target.closest) return;
        const approve = target.closest('[data-ask-apply]');
        if (approve) {
          handleAskApply(approve.dataset.askApply);
          return;
        }
        const dismiss = target.closest('[data-ask-dismiss]');
        if (dismiss) handleAskDismiss(dismiss.dataset.askDismiss);
      });
    }

    ['nice-list', 'naughty-list'].forEach((id) => {
      const container = $(id);
      if (!container) return;
      container.addEventListener('click', (event) => {
        const target = event.target;
        if (!target || !target.closest) return;
        const button = target.closest('[data-item-action]');
        if (!button) return;
        const repo = button.dataset.repo || '';
        const number = Number(button.dataset.number);
        if (!repo || !Number.isFinite(number)) return;
        if (button.dataset.itemAction === 'snooze') {
          const tools = button.closest('.item-tools');
          const select = tools ? tools.querySelector('.snooze-select') : null;
          handleSnooze(repo, number, select ? Number(select.value) : 3);
        } else if (button.dataset.itemAction === 'mute') {
          handleMute(repo, number, true);
        }
      });
    });

    const snoozeList = $('snooze-list');
    if (snoozeList) {
      snoozeList.addEventListener('click', (event) => {
        const target = event.target;
        if (!target || !target.closest) return;
        const wake = target.closest('[data-snooze-wake]');
        if (wake) {
          handleWake(wake.dataset.repo || '', Number(wake.dataset.number));
          return;
        }
        const unmute = target.closest('[data-mute-remove]');
        if (unmute) handleMute(unmute.dataset.repo || '', Number(unmute.dataset.number), false);
      });
    }

    const addRepoBtn = $('add-repo-btn');
    if (addRepoBtn) addRepoBtn.addEventListener('click', addWatchRow);
    const watchlistRows = $('watchlist-rows');
    if (watchlistRows) {
      watchlistRows.addEventListener('click', (event) => {
        const target = event.target;
        if (!target || !target.closest) return;
        const remove = target.closest('[data-remove-row]');
        if (remove) {
          const row = remove.closest('[data-repo-row]');
          if (row) row.remove();
          return;
        }
        const unmute = target.closest('[data-mute-remove]');
        if (unmute) handleMute(unmute.dataset.repo || '', Number(unmute.dataset.number), false);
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
    applySweaterMode(state.sweater, false);
    wireEvents();
    loadState().catch(() => {});
    setInterval(() => {
      if (document.visibilityState !== 'visible' || state.busy) return;
      const dialog = $('key-dialog');
      if (dialog && dialog.open) return;
      const share = $('share-dialog');
      if (share && share.open) return;
      loadState({ silent: true }).catch(() => {});
    }, 30000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
