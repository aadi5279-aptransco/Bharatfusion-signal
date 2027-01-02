// Popup: what the extension sees on this tab, and the start/stop and area buttons. All page text is shown with
// textContent, never as HTML.
const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
let tabId = null;
let monitoring = false;
let serverUrl = 'http://127.0.0.1:8777';
let engineOn = false;
let trendMode = false;

const CHANGE_TEXT = { first: 'first look', none: 'no change', minor: 'small change', major: 'big change' };
const STATE_TEXT = {
  capturing: 'Monitoring', paused: 'Paused', 'no-chart': 'No chart found', 'needs-permission': 'Needs one click',
  error: 'Capture problem', stopped: 'Not monitoring', covered: 'Chart covered',
};

async function currentTabId() {
  if (params.get('tab')) return Number(params.get('tab'));
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab?.id ?? null;
}

const send = (type, extra = {}) => chrome.runtime.sendMessage({ type, tabId, ...extra });

function setField(id, value, source, prefix = 'from ') {
  const el = $(id);
  el.replaceChildren();
  const insufficient = value === null || value === undefined || value === '' || value === 'DATA INSUFFICIENT';
  el.className = insufficient ? 'insufficient' : '';
  el.append(document.createTextNode(insufficient ? 'DATA INSUFFICIENT' : String(value)));
  if (source && !insufficient) {
    const s = document.createElement('span');
    s.className = 'src';
    s.textContent = `${prefix}${source}`;
    el.append(s);
  }
}

const time = ms => (ms ? new Date(ms).toLocaleTimeString() : '—');

function describeChart(page) {
  if (!page?.ok) return null;
  const c = page.chart || {};
  if (!page.region) return null;
  const size = `${page.region.w}×${page.region.h}`;
  if (c.method === 'manual') return `Your selected area · ${size}`;
  const axes = c.includes_axes === true ? ' · price scale inside' : c.includes_axes === false ? ' · price scale may be outside' : '';
  return `${c.library} · ${size}${axes}${c.frame && c.frame !== 'page' ? ` · in a ${c.frame}` : ''}`;
}

async function render() {
  let st;
  try { st = await send('popup:status'); } catch (e) { st = { ok: false, error: String(e) }; }
  if (!st?.ok) { $('engineText').textContent = st?.error || 'The extension is starting.'; return; }
  serverUrl = st.settings.serverUrl;

  const eng = $('engine');
  eng.className = `row between ${st.engine.ok ? 'ok' : 'bad'}`;
  $('engineText').textContent = st.engine.ok ? `Engine on (version ${st.engine.version})` : 'Engine off';
  engineOn = !!st.engine.ok;
  // Chrome keeps running the old extension until it is reloaded, while this popup already shows the engine's new version.
  const own = chrome.runtime.getManifest().version;
  const differs = engineOn && !!st.engine.version && st.engine.version !== own;
  $('oldVersion').classList.toggle('hidden', !differs);
  if (differs) $('oldText').textContent = `Chrome is running extension ${own}, but the engine is ${st.engine.version}. Reload the extension, then press Start monitoring again.`;
  const eb = $('btnEngine');
  eb.classList.remove('hidden');
  eb.textContent = engineOn ? 'Engine Off' : 'Engine On';
  eb.className = `small-btn ${engineOn ? 'danger' : 'primary'}`;
  renderReading(st.reading, st.engine.ok, !!st.info?.lastFrame);

  const page = st.page;
  $('readPage').classList.toggle('hidden', !!page?.ok);
  const parsed = st.parsed || st.info.parsed || null;
  setField('site', parsed?.broker?.name || page?.page?.host || st.info.host || null, null);
  setField('chart', describeChart(page), page?.chart?.method === 'auto' ? `found automatically, ${Math.round((page.chart.confidence || 0) * 100)}% match` : null, '');
  const inst = parsed?.instrument;
  setField('instrument', inst && inst.status !== 'DATA INSUFFICIENT' ? inst.display : null, inst?.source);
  const tf = parsed?.timeframe;
  setField('timeframe', tf && tf.code ? `${tf.label} (${tf.role})` : null, tf?.source);
  const o = parsed?.legend_ohlc;
  setField('ohlc', o ? `O ${o.open} H ${o.high} L ${o.low} C ${o.close}` : null, o ? o.note : null, '');
  if (!st.engine.ok && page?.ok) {
    setField('instrument', null); setField('timeframe', null);
    $('checks').textContent = 'Start the engine to read the instrument and timeframe.';
  } else {
    const notes = [...(parsed?.instrument_checks || []), ...(parsed?.timeframe_checks || [])];
    $('checks').textContent = [notes.length ? `Sources disagree: ${notes.join('; ')}` : '', parsed?.data_delay?.note || '']
      .filter(Boolean).join(' ');
  }

  monitoring = st.monitoring;
  const state = monitoring ? (st.info.state || 'capturing') : 'stopped';
  const stateEl = $('stateText');
  stateEl.className = `state ${monitoring ? state : 'off'}`;
  stateEl.textContent = monitoring ? (STATE_TEXT[state] || state) : 'Not monitoring';
  const btn = $('btnToggle');
  btn.textContent = monitoring ? 'Stop' : 'Start monitoring';
  btn.className = monitoring ? 'danger' : 'primary';
  btn.disabled = false; // Start reads the page itself first, so it also works on a page opened before Reload

  const notes = [];
  if (st.info.note && (monitoring || st.info.state === 'stopped')) notes.push(st.info.note);
  if (st.info.engineError) notes.push(st.info.engineError);
  if (monitoring && !st.captureWithoutClick) notes.push('Chrome forgets the screenshot permission when this page is closed or opens another site; then press this icon once.');
  $('note').textContent = notes.join(' ');
  const ch = st.info.change;
  const sent = st.info.lastFrame;
  $('last').textContent = st.info.lastCaptureAt
    ? `Looked ${time(st.info.lastCaptureAt)} · ${CHANGE_TEXT[ch?.level] || 'change —'}${ch?.pct !== null && ch?.pct !== undefined ? ` (${ch.pct}% of the chart)` : ''} · ${ch?.why ?? ''}${sent ? ` · last sent ${time(st.info.lastSentAt)} (${sent.why})` : ''}`
    : '';
  const img = $('preview');
  if (st.info.preview) { img.src = st.info.preview; img.classList.remove('hidden'); } else img.classList.add('hidden');
}

const fmt = v => (v === null || v === undefined ? '—' : Number(v).toLocaleString('en-IN', { maximumFractionDigits: 4 }));

const clock = t => new Date(t * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });

function timesText(r) {
  if (!r.link) return null;
  if (r.link.status !== 'LINKED') return `not linked: ${r.link.reason || ''}`;
  const t = r.times || {};
  return t.status === 'MATCHED' ? `${clock(t.first_time)} to ${clock(t.last_time)}` : `not matched: ${t.reason || ''}`;
}

function levelsText(lv) {
  if (!lv) return null;
  if (lv.status !== 'READ') return `DATA INSUFFICIENT: ${lv.reason || ''}`;
  const rows = (lv.rows || []).filter(x => x.key);
  return rows.length ? rows.map(x => `${x.key} ${fmt(x.value)}${x.visible ? '' : '*'}`).join(' · ') : null;
}

// The guide from the BharatSignal app's drawings: structure, where the price is, and the levels whose close would
// break something. Text only, built with textContent.
function renderGuide(r, engineOk) {
  const card = $('guideCard');
  const g = r && r.guide;
  card.classList.toggle('hidden', !engineOk || !g);
  if (!engineOk || !g) return;
  const list = $('guideList'), watch = $('watchList');
  list.replaceChildren(); watch.replaceChildren();
  if (g.status !== 'READ') {
    $('guideTf').textContent = 'DATA INSUFFICIENT';
    const li = document.createElement('li'); li.textContent = g.reason || 'No drawings.'; list.append(li);
    $('guideNote').textContent = '';
    return;
  }
  const counts = Object.entries(g.counts || {}).map(([k, v]) => `${v} ${k}`).join(', ');
  $('guideTf').textContent = `${g.tf} · ${g.drawn} drawn`;
  $('guideTf').title = counts;
  for (const s of g.summary || []) { const li = document.createElement('li'); li.textContent = s; list.append(li); }
  if (r.mtf && r.mtf.text) {
    const li = document.createElement('li'); li.className = r.mtf.agree ? 'up' : ''; li.textContent = r.mtf.text; list.append(li);
  }
  for (const w of g.watch || []) {
    const li = document.createElement('li'); li.className = w.side === 'above' ? 'up' : 'down';
    li.textContent = `${w.side === 'above' ? '▲' : '▼'} ${w.text}`; watch.append(li);
  }
  if (!(g.watch || []).length) { const li = document.createElement('li'); li.textContent = 'Nothing near the price.'; watch.append(li); }
  for (const a of g.alerts || []) {
    const li = document.createElement('li'); li.className = a.kind === 'FAILED' ? '' : a.dir > 0 ? 'up' : 'down';
    li.textContent = `${a.text}${a.works === false ? ' (this kind of alert did not work in the back-test)' : a.works ? ' (this kind worked in the back-test)' : ''}`;
    list.append(li);
  }
  $('guideNote').textContent = [g.tested, g.note].filter(Boolean).join(' ');
}

// The company view from the BharatSignal app (a share only): fundamentals and technicals combined, with the investment
// decision and the trading signals kept apart. Text only, built with textContent.
function renderCompany(r, engineOk) {
  const card = $('companyCard');
  const c = r && r.company;
  card.classList.toggle('hidden', !engineOk || !c);
  if (!engineOk || !c) return;
  const sum = $('coSummary'), why = $('coWhy'), trades = $('coTrades');
  sum.replaceChildren(); why.replaceChildren(); trades.replaceChildren();
  const add = (list, text, cls) => { const li = document.createElement('li'); if (cls) li.className = cls; li.textContent = text; list.append(li); };
  if (c.status !== 'READ') {
    $('coDecision').textContent = 'DATA INSUFFICIENT'; $('coDecision').className = 'pill muted';
    add(sum, c.reason || 'No company view.'); $('coHorizon').textContent = ''; $('coNote').textContent = '';
    return;
  }
  const inv = c.investment || {};
  const dec = $('coDecision');
  dec.textContent = `${inv.decision}${inv.conviction ? ' · ' + inv.conviction : ''}`;
  dec.className = `pill ${inv.decision === 'BUY' ? 'good' : inv.decision === 'SELL' ? 'warnpill' : 'muted'}`;
  for (const x of c.summary || []) add(sum, `${x.label}: ${x.value}`);
  $('coHorizon').textContent = inv.horizon ? `· ${inv.horizon}` : '';
  if (inv.rule) add(why, inv.rule);
  for (const w of inv.why || []) add(why, w);
  if (inv.entry_zone) add(why, `Entry zone ${fmt(inv.entry_zone[0])}–${fmt(inv.entry_zone[1])} · stop ${fmt(inv.stop_loss)} (technical invalidation)`);
  for (const t of c.trading || []) {
    const word = String(t.signal || '');
    add(trades, `${t.style}: ${word}${t.note ? ' — ' + t.note : ''}${t.watch_only ? ' (watch-only)' : ''}`,
      word.startsWith('BUY') ? 'up' : word.startsWith('SELL') ? 'down' : '');
  }
  if (!(c.trading || []).length) add(trades, c.technical_reason || 'No technical analysis yet.');
  $('coNote').textContent = [c.preparing ? c.technical_reason : '', c.fundamental ? '' : c.fundamental_reason, c.note].filter(Boolean).join(' ');
}

// Trap and trend-change checks from the chart's own candles (engine/signals.py): work on any chart, with or without the app.
function renderSignals(r, engineOk) {
  const card = $('signalsCard');
  const s = r && r.signals;
  card.classList.toggle('hidden', !engineOk || !s);
  if (!engineOk || !s) return;
  const list = $('sgList');
  list.replaceChildren();
  const add = (text, cls) => { const li = document.createElement('li'); if (cls) li.className = cls; li.textContent = text; list.append(li); };
  if (s.status !== 'READ') { $('sgContext').textContent = 'DATA INSUFFICIENT'; add(s.reason || 'Not enough candles.'); $('sgNote').textContent = ''; return; }
  const c = s.context || {};
  $('sgContext').textContent = `${c.trend || '—'} · RSI ${c.rsi ?? '—'}`;
  for (const e of s.items || []) {
    const t = e.tested;
    const note = !t ? '' : t.works ? ' (passed the back-test on daily charts: a small edge, not a promise)'
      : String(t.line || '').startsWith('Not tested') ? ' (not tested on this timeframe: watch-only)' : ' (lost after costs in the back-test: watch-only)';
    const li = document.createElement('li');
    li.className = e.dir > 0 ? 'up' : e.dir < 0 ? 'down' : '';
    li.textContent = `${e.candles_ago ? e.candles_ago + ' candle(s) ago: ' : 'Last candle: '}${e.text}${note}`;
    if (t && t.line) li.title = t.line;
    list.append(li);
    continue;
    add(`${e.text}`,
      e.dir > 0 ? 'up' : e.dir < 0 ? 'down' : '');
  }
  if (!(s.items || []).length) add('No trap, sweep, change of character, divergence or compression on the last 3 candles.');
  $('sgNote').textContent = [s.tested, s.volume === 'none read' ? 'No volume bars read on this chart: divergences use price and RSI only.' : ''].filter(Boolean).join(' ');
}

// STRONG BUY / STRONG SELL / NO TRADE (engine/verdict.py): STRONG only from a rule that passed its back-test on both periods.
function renderVerdict(r, engineOk) {
  const card = $('verdictCard');
  const v = r && r.verdict;
  card.classList.toggle('hidden', !engineOk || !v);
  if (!engineOk || !v) return;
  const strong = String(v.call || '').startsWith('STRONG');
  card.className = `card verdict ${strong ? (v.side === 'BUY' ? 'buy' : 'sell') : 'none'}`;
  $('vCall').textContent = v.call || 'NO TRADE';
  $('vRule').textContent = strong ? (v.waiting ? 'enter only on the break' : 'today') : 'no tested rule fires';
  const lv = [];
  if (strong) {
    if (Number.isFinite(v.entry)) lv.push(`${v.waiting ? (v.side === 'BUY' ? 'Buy above' : 'Sell below') : 'Entry'} ${fmt(v.entry)}`);
    if (Number.isFinite(v.stop)) lv.push(`Stop ${fmt(v.stop)}`);
    if (Number.isFinite(v.target)) lv.push(`Target ${fmt(v.target)}`);
    if (v.exit_rule) lv.push(v.exit_rule);
  }
  $('vLevels').textContent = lv.join(' · ');
  const ul = $('vWhy');
  ul.replaceChildren(...(v.why || []).slice(0, 4).map(t => { const li = document.createElement('li'); li.textContent = t; return li; }));
  $('vLean').textContent = v.lean && v.lean.length ? `${v.lean_note || 'Watch-only'} ${v.lean.join(' · ')}` : '';
}

// Call buildup against put buildup and the OI support and resistance of the index, from the BharatSignal app's option chain.
// Watch-only: its back-test did not pass, so it never changes the verdict above it.
const oiAmount = v => !Number.isFinite(v) ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') +
  (Math.abs(v) >= 1e7 ? (Math.abs(v) / 1e7).toFixed(2) + ' crore' : Math.abs(v) >= 1e5 ? (Math.abs(v) / 1e5).toFixed(1) + ' lakh' : fmt(Math.abs(v)));
function renderOptions(r, engineOk) {
  const card = $('oiCard');
  const o = r && r.options;
  card.classList.toggle('hidden', !engineOk || !o);
  if (!engineOk || !o) return;
  const list = $('oiList'), plans = $('oiPlans');
  list.replaceChildren(); plans.replaceChildren();
  const add = (ul, text, cls) => { const li = document.createElement('li'); if (cls) li.className = cls; li.textContent = text; ul.append(li); };
  $('oiTitle').textContent = `Option writers · ${o.symbol || ''}`;
  const side = $('oiSide');
  const read = o.status === 'READ';
  side.textContent = read ? o.side : o.preparing ? 'reading…' : 'DATA INSUFFICIENT';
  side.className = `pill ${o.side === 'BULLISH' ? 'good' : o.side === 'BEARISH' ? 'warnpill' : 'muted'}`;
  $('oiBuildup').textContent = read ? o.buildup || '' : '';
  $('oiAction').textContent = read ? o.action || '' : '';
  $('oiPlanHead').classList.toggle('hidden', !read || !(o.plans || []).length);
  if (!read) { add(list, o.reason || 'No reading.'); $('oiNote').textContent = ''; return; }
  $('oiPlanNote').textContent = o.expiry_day ? '(levels only: expiry day)' : '(watch-only)';
  if (o.why) add(list, o.why);
  for (const w of [o.day, o.hour]) {
    if (w) add(list, `Since ${w.since}: calls ${oiAmount(w.ce_added)}, puts ${oiAmount(w.pe_added)}`, w.side === 'BULLISH' ? 'up' : w.side === 'BEARISH' ? 'down' : '');
  }
  if (o.resistance) add(list, `Resistance ${fmt(o.resistance.strike)} (most call OI, ${String(o.resistance.state || '').toLowerCase()})`, 'down');
  if (o.support) add(list, `Support ${fmt(o.support.strike)} (most put OI, ${String(o.support.state || '').toLowerCase()})`, 'up');
  add(list, `Price ${fmt(o.spot)}: ${String(o.where || '').toLowerCase()}`);
  for (const p of o.plans || []) {
    add(plans, `${p.option}: ${p.trigger}. Index entry ${fmt(p.entry)}, stop ${fmt(p.stop)}, target ${fmt(p.target)}`, p.option === 'CE' ? 'up' : 'down');
  }
  const at = o.built ? new Date(o.built).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit' }) : '';
  $('oiNote').textContent = [`Expiry ${o.expiry || '—'}, read ${at}${o.live ? '' : ' (market closed)'}${o.stale ? ', being read again' : ''}.`, o.tested].filter(Boolean).join(' ');
}

// The Trendlines button (engine/trendlines.py): direction, support, resistance and every line. Text only, built with textContent.
function renderTrend(r, engineOk, sent) {
  const btn = $('btnTrend');
  btn.textContent = trendMode ? 'Close trendline analysis' : 'Trendline analysis';
  btn.className = `wide ${trendMode ? '' : 'primary'}`;
  btn.setAttribute('aria-pressed', String(trendMode));
  $('trendCard').classList.toggle('hidden', !trendMode);
  if (!trendMode) return;
  const t = r && r.trend, li = (text, cls) => { const x = document.createElement('li'); if (cls) x.className = cls; x.textContent = text; return x; };
  const card = $('trendCard'), read = engineOk && t?.status === 'READ';
  const word = read ? t.direction.word : '';
  card.className = `card trend verdict ${word === 'UP' ? 'buy' : word === 'DOWN' ? 'sell' : 'none'}`;
  for (const id of ['tlLevels', 'tlLines', 'tlWhy']) $(id).replaceChildren();
  if (!read) {
    $('tlWord').textContent = engineOk ? 'Reading the chart…' : 'Engine off';
    $('tlTf').textContent = $('tlNote').textContent = '';
    $('tlTurn').textContent = !engineOk ? 'Press Engine On first.' : t?.reason || (sent ? 'The newest picture is being read: this takes a few seconds.' : 'Keep the chart open on the page. The analysis starts by itself.');
    return;
  }
  $('tlWord').textContent = `${{ UP: '▲ UP', DOWN: '▼ DOWN', SIDEWAYS: '◆ SIDEWAYS' }[word]}${t.direction.strong ? ' · strong' : ''}`;
  $('tlTf').textContent = `${t.tf || ''} · price ${fmt(t.price)}`;
  $('tlTurn').textContent = t.turn || '';
  const cell = (z, k, mark) => { const td = document.createElement('td'); if (z) { const b = document.createElement('b'); b.textContent = `${mark}${k + 1} ${fmt(z.price)}`; b.className = mark === 'S' ? 'up' : 'down';
    const s = document.createElement('div'); s.className = 'small muted'; s.textContent = `${z.strength} · ${z.why}`; td.append(b, s); } else if (!k) td.textContent = 'none near the price'; return td; };
  for (let k = 0; k < Math.max(1, t.support.length, t.resistance.length); k++) { const tr = document.createElement('tr'); tr.append(cell(t.support[k], k, 'S'), cell(t.resistance[k], k, 'R')); $('tlLevels').append(tr); }
  for (const x of t.lines) $('tlLines').append(li(x));
  for (const v of t.direction.votes) $('tlWhy').append(li(`${v.points > 0 ? '+' : v.points < 0 ? '−' : ''}${Math.abs(v.points)}  ${v.text}`, v.points > 0 ? 'up' : v.points < 0 ? 'down' : ''));
  $('tlNote').textContent = `${t.tested} Read from ${t.candles} ${t.source}.`;
}

function renderReading(r, engineOk, sent) {
  renderTrend(r, engineOk, sent);
  renderVerdict(r, engineOk);
  renderOptions(r, engineOk);
  renderGuide(r, engineOk);
  renderSignals(r, engineOk);
  renderCompany(r, engineOk);
  const card = $('readingCard');
  card.classList.toggle('hidden', !engineOk);
  if (!engineOk) return;
  const conf = $('readConf');
  if (!r) {
    conf.textContent = 'not read yet';
    for (const id of ['rPrice', 'rScale', 'rCandles', 'rLast', 'rLines', 'rTimes', 'rLevels']) setField(id, '—', null);
    $('rChecks').textContent = sent ? 'The engine is reading the newest picture: this takes a few seconds.'
      : 'Start monitoring or press Capture now: the engine reads each new picture.';
    return;
  }
  conf.textContent = `${r.status} · ${r.confidence}% sure`;
  conf.className = `pill ${r.confidence >= 80 ? 'good' : r.confidence >= 50 ? 'muted' : 'warnpill'}`;
  setField('rPrice', r.current_price ?? null, r.current_price !== null && r.current_price !== undefined ? r.current_source : null);
  setField('rScale', r.scale ? `${r.scale}, ${fmt(r.price_per_px)} per pixel` : null,
    r.scale ? (r.scale_basis === 'user-calibrated' ? 'your two-point calibration' : `${r.scale_labels} labels, fit ±${r.scale_fit_px} px`) : null, '');
  setField('rTimes', timesText(r), r.link && r.link.status === 'LINKED' ? `${r.link.symbol} ${r.link.timeframe} candles from the BharatSignal app` : null, '');
  setField('rLevels', levelsText(r.levels), r.levels && r.levels.status === 'READ' ? 'BharatSignal app (Dhan); * = off screen' : null, '');
  setField('rCandles', r.candles ? `${r.candles} found` : null, r.precision ? `each price ± ${fmt(r.precision)} (one pixel)` : null, '');
  const l = r.last_candle;
  setField('rLast', l ? `${l.dir === 'up' ? '▲' : '▼'} O ${fmt(l.o)} H ${fmt(l.h)} L ${fmt(l.l)} C ${fmt(l.c)}` : null,
    l ? 'calculated from pixels; may still be forming' : null, '');
  setField('rLines', r.lines?.length ? r.lines.map(x => `${x.name || x.colour} ${fmt(x.last)}`).join(' · ') : 'none seen', null);
  $('rChecks').textContent = r.reason ? r.reason
    : [...(r.warnings || []), r.failed?.length ? `Checks that disagree: ${r.failed.join('; ')}` : `${r.checks_passed} cross-checks agree.`].join(' ');
  $('rChecks').className = `small ${r.failed?.length || r.reason || r.warnings?.length ? 'warn' : 'muted'}`;
}

async function act(fn) {
  document.querySelectorAll('button').forEach(b => { b.disabled = true; });
  try {
    const r = await fn();
    if (r && r.ok === false && r.error) $('note').textContent = r.error;
  } finally {
    document.querySelectorAll('button').forEach(b => { b.disabled = false; });
    await render();
  }
}

async function main() {
  tabId = await currentTabId();
  if (tabId === null) { $('engineText').textContent = 'No tab.'; return; }
  $('btnToggle').addEventListener('click', () => act(() => send(monitoring ? 'popup:stop' : 'popup:start')));
  $('btnCapture').addEventListener('click', () => act(() => send('popup:capture')));
  $('btnEngine').addEventListener('click', () => act(async () => {
    $('engineText').textContent = engineOn ? 'Turning the engine off…' : 'Starting the engine…';
    return send(engineOn ? 'popup:engine-off' : 'popup:engine-on');
  }));
  $('btnReload').addEventListener('click', () => chrome.runtime.reload());
  $('btnHighlight').addEventListener('click', () => act(() => send('popup:to-content', { action: 'cr:highlight' })));
  $('btnClear').addEventListener('click', () => act(() => send('popup:to-content', { action: 'cr:clear-region' })));
  $('btnTrend').addEventListener('click', () => act(async () => {
    trendMode = !trendMode;
    await chrome.storage.local.set({ trendMode });              // the page's own copy listens to this and draws only the trendlines
    return trendMode && engineOn ? send('popup:capture') : { ok: true };
  }));
  $('btnRead').addEventListener('click', () => act(() => send('popup:read-page')));
  $('btnSelect').addEventListener('click', async () => {
    const r = await send('popup:to-content', { action: 'cr:select-region' });
    if (r?.ok && !params.get('tab')) window.close(); // the page needs the mouse now
    else if (r?.error) $('note').textContent = r.error;
  });
  $('openEngine').addEventListener('click', e => { e.preventDefault(); chrome.tabs.create({ url: `${serverUrl}/` }); });
  $('openOptions').addEventListener('click', e => { e.preventDefault(); chrome.runtime.openOptionsPage(); });
  trendMode = !!(await chrome.storage.local.get('trendMode')).trendMode;
  await render();
  setInterval(render, 2000);
}

main();
