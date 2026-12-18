// Popup: what the extension sees on this tab, and the start/stop and area buttons. All page text is shown with
// textContent, never as HTML.
const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
let tabId = null;
let monitoring = false;
let serverUrl = 'http://127.0.0.1:8777';

const CHANGE_TEXT = { first: 'first look', none: 'no change', minor: 'small change', major: 'big change' };
const STATE_TEXT = {
  capturing: 'Monitoring', paused: 'Paused', 'no-chart': 'No chart found', 'needs-permission': 'Needs one click',
  error: 'Capture problem', stopped: 'Not monitoring',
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
  eng.className = `row ${st.engine.ok ? 'ok' : 'bad'}`;
  $('engineText').textContent = st.engine.ok ? `Engine running (version ${st.engine.version}) on this PC`
    : 'Engine not running: double-click START_CHART_READER.bat';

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
    $('checks').textContent = notes.length ? `Sources disagree: ${notes.join('; ')}` : '';
  }

  monitoring = st.monitoring;
  const state = monitoring ? (st.info.state || 'capturing') : 'stopped';
  const stateEl = $('stateText');
  stateEl.className = `state ${monitoring ? state : 'off'}`;
  stateEl.textContent = monitoring ? (STATE_TEXT[state] || state) : 'Not monitoring';
  const btn = $('btnToggle');
  btn.textContent = monitoring ? 'Stop' : 'Start monitoring';
  btn.className = monitoring ? 'danger' : 'primary';
  btn.disabled = !page?.ok && !monitoring;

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
  $('btnHighlight').addEventListener('click', () => act(() => send('popup:to-content', { action: 'cr:highlight' })));
  $('btnClear').addEventListener('click', () => act(() => send('popup:to-content', { action: 'cr:clear-region' })));
  $('btnRead').addEventListener('click', () => act(() => send('popup:read-page')));
  $('btnSelect').addEventListener('click', async () => {
    const r = await send('popup:to-content', { action: 'cr:select-region' });
    if (r?.ok && !params.get('tab')) window.close(); // the page needs the mouse now
    else if (r?.error) $('note').textContent = r.error;
  });
  $('openEngine').addEventListener('click', e => { e.preventDefault(); chrome.tabs.create({ url: `${serverUrl}/` }); });
  $('openOptions').addEventListener('click', e => { e.preventDefault(); chrome.runtime.openOptionsPage(); });
  await render();
  setInterval(render, 2000);
}

main();
