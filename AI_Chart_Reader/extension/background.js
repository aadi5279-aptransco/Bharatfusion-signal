// AI Chart Reader background worker.
// Takes a screenshot of the visible tab only when the monitored chart tab is the one on screen, crops it to the
// chart area at once (the rest of the broker page never leaves this worker), checks what changed and sends the
// chart picture to the engine on this PC. It never clicks, types, reads cookies or touches orders.
import { loadSettings } from './lib/settings.js';
import { grayThumb, changedPct, classify, decide, toBase64, fromBase64 } from './lib/frame_diff.js';
import { fresh, toPage, remember } from './lib/overlay.js';

const VERSION = chrome.runtime.getManifest().version;
const HEARTBEAT_MS = 15000;
const CAPTURE_GAP_MS = 600; // Chrome allows two screenshots a second.
const PREVIEW_W = 360;

const sleep = ms => new Promise(r => setTimeout(r, ms));
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

// ---------------------------------------------------------------- saved state (the worker sleeps between ticks)

async function getMonitored() {
  const { monitored = {} } = await chrome.storage.session.get('monitored');
  return monitored;
}
async function setMonitored(m) { await chrome.storage.session.set({ monitored: m }); }
async function tabInfo(tabId) {
  const key = `tab:${tabId}`;
  return (await chrome.storage.session.get(key))[key] || {};
}
async function saveTabInfo(tabId, info) { await chrome.storage.session.set({ [`tab:${tabId}`]: info }); }
async function installId() {
  let { installId: id } = await chrome.storage.local.get('installId');
  if (!id) { id = crypto.randomUUID().replace(/-/g, '').slice(0, 10); await chrome.storage.local.set({ installId: id }); }
  return id;
}
const sourceIdOf = async tabId => `${await installId()}:${tabId}`;

// ---------------------------------------------------------------- engine on this PC

async function engine(path, { method = 'GET', body, json, timeout = 8000 } = {}) {
  const s = await loadSettings();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const headers = method === 'POST' ? { 'X-Chart-Reader': '1' } : {};
    if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
    let r;
    try {
      r = await fetch(s.serverUrl + path, { method, headers, body, signal: ctrl.signal, cache: 'no-store', credentials: 'omit' });
    } catch (e) {
      throw new Error(`The engine is not running at ${s.serverUrl}. Start it with START_CHART_READER.bat.`);
    }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `The engine answered ${r.status}.`);
    return data;
  } finally { clearTimeout(timer); }
}

// ---------------------------------------------------------------- screenshots, one at a time

let chain = Promise.resolve();
let lastShotAt = 0;
function captureWindow(windowId) {
  const run = async () => {
    const wait = CAPTURE_GAP_MS - (Date.now() - lastShotAt);
    if (wait > 0) await sleep(wait);
    try { return await chrome.tabs.captureVisibleTab(windowId, { format: 'png' }); }
    finally { lastShotAt = Date.now(); }
  };
  const p = chain.then(run, run);
  chain = p.catch(() => {});
  return p;
}

async function blobToDataUrl(blob) {
  const u8 = new Uint8Array(await blob.arrayBuffer());
  return `data:${blob.type};base64,${toBase64(u8)}`;
}

async function preview(canvas) {
  const w = Math.min(PREVIEW_W, canvas.width);
  const h = Math.max(1, Math.round((canvas.height * w) / canvas.width));
  const small = new OffscreenCanvas(w, h);
  small.getContext('2d').drawImage(canvas, 0, 0, w, h);
  return blobToDataUrl(await small.convertToBlob({ type: 'image/jpeg', quality: 0.72 }));
}

// What identifies the chart: if this changes, the user switched instrument, timeframe or chart area.
function signature(msg) {
  const t = msg.texts || {};
  const r = msg.region || {};
  const title = String(msg.page?.title || '').replace(/[-+]?[\d,]+(\.\d+)?%?|[▲▼△▽]/g, '').trim();
  return JSON.stringify([t.symbol_text, t.legend_title, t.interval_text, msg.page?.path, title,
    Math.round((r.w || 0) / 40), Math.round((r.h || 0) / 40), msg.chart?.method]);
}

function buildMeta(msg, x) {
  return {
    source_id: x.sourceId, captured_at: new Date().toISOString(), reason: x.reason, change_level: x.level,
    change_pct: x.pct, meta_changed: !!x.metaChanged, capture_s: x.s.captureSec, extension_version: VERSION,
    page: msg.page || {}, texts: msg.texts || {},
    chart: { ...(msg.chart || {}), region: msg.region, viewport: msg.viewport, image: x.image || null },
    pointer_over_chart: !!msg.pointerOverChart, tab_visible: msg.visibility === 'visible',
  };
}

// ---------------------------------------------------------------- drawings over the chart (Phase 5)
// The newest reading of this chart as shapes, turned into page pixels, but only while the screen still matches the
// picture it was read from (a ticking candle is fine; a scroll, zoom or new candle is not: then nothing is drawn until
// the new picture has been read).
async function overlayFor(info, thumb, region, s) {
  const key = info.parsed?.chart_key;
  if (!s.showDrawings) return { off: true };
  if (!key || !region) return null;
  let p;
  try { p = await engine(`/api/overlay?chart_key=${encodeURIComponent(key)}`, { timeout: 3000 }); } catch { return null; }
  if (!p || p.status !== 'READY') return { stale: true, why: p?.reason || 'No drawings yet.' };
  // An unchanged chart is not read again: its reading keeps the first picture's number, and same_frames names the others.
  const id = [p.frame_id, ...(p.same_frames || [])].sort((a, b) => b - a).find(i => info.frameThumbs?.[String(i)]);
  const f = fresh(id ? fromBase64(info.frameThumbs[String(id)]) : null, thumb, s);
  if (!f.fresh) return { stale: true, why: f.why, frameId: p.frame_id };
  return { ...toPage(p, region), frameId: id };
}

// After a picture is sent its reading takes a few seconds: ask again until it is there, then hand it to the page.
async function followOverlay(tabId, frameId) {
  for (let i = 0; i < 14; i++) {
    await sleep(1500);
    const info = await tabInfo(tabId);
    if (!info.thumb || !info.region) return;
    if (info.lastFrame?.id !== frameId) return;                 // a newer picture took over
    const s = await loadSettings();
    const o = await overlayFor(info, fromBase64(info.thumb), info.region, s);
    if (o && !o.stale && o.frameId === frameId) {
      try { await toContent(tabId, { type: 'cr:overlay', overlay: o }); } catch { /* page gone */ }
      return;
    }
  }
}

// ---------------------------------------------------------------- toolbar badge

const BADGE = {
  capturing: ['ON', '#16a34a'], paused: ['II', '#64748b'], 'no-chart': ['?', '#d97706'],
  'needs-permission': ['!', '#dc2626'], error: ['!', '#dc2626'], stopped: ['', '#64748b'], covered: ['!', '#d97706'],
};
async function setBadge(tabId, state) {
  const [text, color] = BADGE[state] || ['', '#64748b'];
  try {
    await chrome.action.setBadgeText({ tabId, text });
    await chrome.action.setBadgeBackgroundColor({ tabId, color });
  } catch { /* tab closed */ }
}

// ---------------------------------------------------------------- one look at the chart

async function finish(tabId, info, result, s) {
  const now = Date.now();
  const changed = info.state !== result.state || info.note !== result.note;
  info.state = result.state;
  info.note = result.note;
  info.lastLookAt = now;
  if (!result.sent && (changed || !info.lastContactAt || now - info.lastContactAt >= HEARTBEAT_MS)) {
    try {
      await engine('/api/heartbeat', {
        method: 'POST', timeout: 4000,
        json: { source_id: await sourceIdOf(tabId), state: result.state, note: result.note, host: info.host || null,
          chart_key: info.parsed?.chart_key || null, capture_s: s.captureSec },
      });
      info.lastContactAt = now;
      info.engineError = null;
    } catch (e) { info.engineError = String(e.message || e); }
  }
  await saveTabInfo(tabId, info);
  if ((await getMonitored())[tabId]) await setBadge(tabId, result.state);
  return { ...result, engineError: info.engineError || null };
}

// Monitoring needs the engine. When it is off, however it was turned off (the popup, the captures page, closing its
// window, the setup), monitoring stops at the next look instead of taking pictures nobody reads.
const ENGINE_GONE = 'Stopped because the engine is off. Turn it on (Engine On), then press Start monitoring.';

async function engineAnswers() {
  for (let i = 0; i < 2; i++) {
    try {
      if ((await engine('/api/ping', { timeout: 2000 }))?.app === 'AI Chart Reader') return true;
    } catch { /* asked again once below */ }
    if (i === 0) await sleep(500);
  }
  return false;
}

async function handleTick(msg, sender) {
  const tabId = sender.tab?.id;
  if (tabId === undefined || sender.frameId !== 0) return { ok: false, error: 'Only the top page may ask for a capture.' };
  const monitored = await getMonitored();
  const manual = msg.reason === 'manual';
  if (!monitored[tabId] && !manual) return { ok: true, monitoring: false };
  if (!manual && !(await engineAnswers())) {
    await stop(tabId, ENGINE_GONE);
    return { ok: true, monitoring: false, state: 'stopped', note: ENGINE_GONE };
  }
  const s = await loadSettings();
  const info = await tabInfo(tabId);
  info.host = msg.page?.host || info.host;
  const base = { ok: true, monitoring: !!monitored[tabId] };

  const tab = await chrome.tabs.get(tabId);
  const win = await chrome.windows.get(tab.windowId);
  let pause = null;
  if (!tab.active) pause = ['paused', 'The chart tab is not the selected tab in its window, so it is not being watched.'];
  else if (win.state === 'minimized') pause = ['paused', 'The browser window is minimised, so the chart is not being watched.'];
  else if (msg.visibility !== 'visible') pause = ['paused', 'The chart tab is hidden, so the chart is not being watched.'];
  else if (!msg.region || !msg.viewport?.w) pause = ['no-chart', 'No chart found on this page. Open the extension and press "Select chart area".'];
  else if (msg.covered?.blocks) {
    // A picture now would show the site's box, not the candles, and the drawings would be painted over that box.
    pause = ['covered', `About ${Math.round(msg.covered.share * 100)}% of the chart is covered by ${msg.covered.what || 'something'}. `
      + 'Close it so the whole chart can be read; no picture is taken meanwhile.'];
  }
  if (pause) {
    const out = { ...base, state: pause[0], note: pause[1] };
    if (pause[0] === 'covered') out.overlay = { stale: true, why: 'something covers the chart' };
    return finish(tabId, info, out, s);
  }

  let dataUrl;
  try {
    dataUrl = await captureWindow(tab.windowId);
  } catch (e) {
    const text = String(e?.message || e);
    const perm = /activeTab|all_urls|permission|cannot be scripted|Cannot access/i.test(text);
    return finish(tabId, info, {
      ...base, state: perm ? 'needs-permission' : 'error',
      note: perm ? 'Chrome needs one click: press the AI Chart Reader icon on this tab (or allow capture without a click in Settings).'
        : `The screenshot failed: ${text.slice(0, 140)}`,
    }, s);
  }
  if (!(await chrome.tabs.get(tabId)).active) {
    return finish(tabId, info, { ...base, state: 'paused', note: 'Another tab came to the front during the capture; it was thrown away.' }, s);
  }

  const bitmap = await createImageBitmap(await (await fetch(dataUrl)).blob());
  const sx = bitmap.width / msg.viewport.w;
  const sy = bitmap.height / msg.viewport.h;
  const r = msg.region;
  const x = clamp(Math.round(r.x * sx), 0, bitmap.width - 1);
  const y = clamp(Math.round(r.y * sy), 0, bitmap.height - 1);
  const w = clamp(Math.round(r.w * sx), 1, bitmap.width - x);
  const h = clamp(Math.round(r.h * sy), 1, bitmap.height - y);
  if (w < 100 || h < 60) {
    bitmap.close();
    return finish(tabId, info, { ...base, state: 'no-chart', note: 'The chart area is too small to read. Select a bigger area.' }, s);
  }
  const canvas = new OffscreenCanvas(w, h);
  canvas.getContext('2d').drawImage(bitmap, x, y, w, h, 0, 0, w, h);
  bitmap.close();

  const now = Date.now();
  const thumb = grayThumb(canvas);
  const pct = info.thumb ? changedPct(fromBase64(info.thumb), thumb) : null;
  const level = classify(pct, s);
  const sig = signature(msg);
  const metaChanged = !!info.signature && info.signature !== sig;
  const verdict = decide({ reason: msg.reason, level, metaChanged, lastSentAt: info.lastSentAt || null, now, s });
  info.thumb = toBase64(thumb);
  info.signature = sig;
  info.lastCaptureAt = now;
  info.change = { level, pct, why: verdict.why };
  info.image = { w, h };
  info.region = msg.region;

  const result = { ...base, state: 'capturing', note: 'Watching the chart.', change: info.change, sent: false };
  if (verdict.send) {
    const meta = buildMeta(msg, {
      sourceId: await sourceIdOf(tabId), reason: metaChanged ? 'meta' : msg.reason, level, pct, metaChanged, s, image: { w, h },
    });
    const form = new FormData();
    form.append('meta', JSON.stringify(meta));
    form.append('image', await canvas.convertToBlob({ type: 'image/png' }), 'chart.png');
    try {
      const saved = await engine('/api/capture', { method: 'POST', body: form, timeout: 15000 });
      info.lastSentAt = now;
      info.lastContactAt = now;
      info.engineError = null;
      info.parsed = saved.parsed;
      info.lastFrame = { id: saved.frame_id, archived: saved.archived, why: saved.why, at: saved.received_at };
      info.frameThumbs = remember(info.frameThumbs, saved.frame_id, info.thumb);
      result.sent = true;
    } catch (e) {
      info.engineError = String(e.message || e);
      result.note = 'Watching the chart, but the engine did not take the picture.';
    }
    info.preview = await preview(canvas);
  } else if (!info.preview) {
    info.preview = await preview(canvas);
  }
  result.overlay = await overlayFor(info, thumb, msg.region, s);
  const out = await finish(tabId, info, result, s);
  if (result.sent && s.showDrawings) followOverlay(tabId, info.lastFrame.id).catch(() => {});
  return out;
}

// ---------------------------------------------------------------- commands from the popup and shortcuts

async function contentReady(tabId) {
  try {
    const r = await chrome.tabs.sendMessage(tabId, { type: 'cr:ping' }, { frameId: 0 });
    if (r?.ok) return true;
  } catch { /* not loaded */ }
  try {
    await chrome.scripting.executeScript({ target: { tabId, allFrames: true }, files: ['content.js'] });
    await sleep(150);
    const r = await chrome.tabs.sendMessage(tabId, { type: 'cr:ping' }, { frameId: 0 });
    return !!r?.ok;
  } catch {
    return false;
  }
}

const toContent = (tabId, msg) => chrome.tabs.sendMessage(tabId, msg, { frameId: 0 });

async function start(tabId) {
  if (!(await contentReady(tabId))) {
    return { ok: false, error: 'The extension cannot read this page (browser pages and the Web Store are closed to extensions).' };
  }
  const m = await getMonitored();
  m[tabId] = { since: Date.now() };
  await setMonitored(m);
  const info = await tabInfo(tabId);
  for (const k of ['thumb', 'signature', 'lastSentAt', 'preview', 'lastFrame', 'frameThumbs', 'region']) delete info[k];
  await saveTabInfo(tabId, info);
  const s = await loadSettings();
  await toContent(tabId, { type: 'cr:monitor', on: true, captureSec: s.captureSec, showOutline: s.showOutline, showDrawings: s.showDrawings });
  const res = await toContent(tabId, { type: 'cr:tick-now', reason: 'start' });
  return { ok: true, result: res };
}

async function stop(tabId, note = 'Stopped by you.') {
  const m = await getMonitored();
  delete m[tabId];
  await setMonitored(m);
  try { await toContent(tabId, { type: 'cr:monitor', on: false }); } catch { /* page gone */ }
  await setBadge(tabId, 'stopped');
  const info = await tabInfo(tabId);
  info.state = 'stopped';
  info.note = note;
  await saveTabInfo(tabId, info);
  try {
    await engine('/api/heartbeat', { method: 'POST', timeout: 3000,
      json: { source_id: await sourceIdOf(tabId), state: 'stopped', note, host: info.host || null } });
  } catch { /* engine off */ }
  return { ok: true };
}

// ---------------------------------------------------------------- Engine On / Off
// On: Chrome starts the small helper that SETUP_CHART_READER.bat registered (tools/native_host.py); it can only
// start the engine. Off: the engine's own stop route; monitoring stops first so nothing is captured meanwhile.
const HOST_NAME = 'com.aichartreader.engine';
const portOf = url => { try { return Number(new URL(url).port) || 80; } catch { return 8777; } };

async function engineOn() {
  const s = await loadSettings();
  try {
    const r = await chrome.runtime.sendNativeMessage(HOST_NAME, { cmd: 'start', port: portOf(s.serverUrl) });
    return r && typeof r === 'object' ? r : { ok: false, error: 'No answer from the Engine On helper.' };
  } catch (e) {
    return { ok: false, state: 'no helper',
      error: 'The Engine On switch is not set up on this PC. Run SETUP_CHART_READER.bat once, or double-click START_CHART_READER.bat.' };
  }
}

async function engineOff() {
  const monitored = await getMonitored();
  for (const id of Object.keys(monitored)) {
    try { await stop(Number(id), 'Stopped because the engine was turned off.'); } catch { /* a closed tab must not keep the engine on */ }
  }
  try {
    const r = await engine('/api/stop', { method: 'POST', json: {}, timeout: 4000 });
    // The engine closes about a second after it answers; wait for that, so the popup does not still say "Engine on".
    for (let i = 0; i < 16; i++) {
      await sleep(250);
      try { await engine('/api/ping', { timeout: 500 }); } catch { break; }
    }
    return r;
  } catch (e) {
    return { ok: false, error: 'The engine did not answer: it may already be off.' };
  }
}

async function captureNow(tabId) {
  if (!(await contentReady(tabId))) return { ok: false, error: 'The extension cannot read this page.' };
  return { ok: true, result: await toContent(tabId, { type: 'cr:tick-now', reason: 'manual' }) };
}

async function popupStatus(tabId) {
  const monitored = await getMonitored();
  const info = await tabInfo(tabId);
  const s = await loadSettings();
  let page = null;
  try { page = await toContent(tabId, { type: 'cr:describe' }); } catch { page = null; }
  let engineInfo;
  try { engineInfo = await engine('/api/ping', { timeout: 2500 }); } catch (e) { engineInfo = { ok: false, error: String(e.message || e) }; }
  let parsed = null;
  if (page?.ok && engineInfo.ok) {
    try {
      parsed = (await engine('/api/parse', { method: 'POST', timeout: 3000, json: buildMeta(page, { s, sourceId: await sourceIdOf(tabId), reason: 'look' }) })).parsed;
    } catch { parsed = null; }
  }
  let reading = null;
  const key = parsed?.chart_key || info.parsed?.chart_key;
  if (engineInfo.ok && key) {
    try { reading = (await engine(`/api/readings/latest?short=1&chart_key=${encodeURIComponent(key)}`, { timeout: 2500 })).reading; } catch { reading = null; }
  }
  const { thumb, signature: _sig, frameThumbs: _ft, ...shown } = info;
  return {
    ok: true, tabId, monitoring: !!monitored[tabId], info: shown, page, engine: engineInfo, parsed, settings: s,
    reading,
    captureWithoutClick: await chrome.permissions.contains({ origins: ['<all_urls>'] }),
  };
}

// ---------------------------------------------------------------- message routing

const fromExtensionPage = sender => sender.id === chrome.runtime.id && String(sender.url || '').startsWith(chrome.runtime.getURL(''));
const fromContent = sender => sender.id === chrome.runtime.id && sender.tab && !fromExtensionPage(sender);

const HANDLERS = {
  tick: (m, sender) => fromContent(sender) ? handleTick(m, sender) : { ok: false },
  'content:hello': async (m, sender) => {
    if (!fromContent(sender) || sender.frameId !== 0) return { monitoring: false };
    const on = !!(await getMonitored())[sender.tab.id];
    const s = await loadSettings();
    if (on) await setBadge(sender.tab.id, 'capturing');
    return { monitoring: on, captureSec: s.captureSec, showOutline: s.showOutline, showDrawings: s.showDrawings };
  },
  'content:open-viewer': async (m, sender) => {
    if (!fromContent(sender)) return { ok: false };
    const s = await loadSettings();
    await chrome.tabs.create({ url: `${s.serverUrl}/` });
    return { ok: true };
  },
  'popup:status': (m, sender) => fromExtensionPage(sender) ? popupStatus(m.tabId) : { ok: false },
  'popup:start': (m, sender) => fromExtensionPage(sender) ? start(m.tabId) : { ok: false },
  'popup:stop': (m, sender) => fromExtensionPage(sender) ? stop(m.tabId) : { ok: false },
  'popup:capture': (m, sender) => fromExtensionPage(sender) ? captureNow(m.tabId) : { ok: false },
  'popup:engine-on': (m, sender) => fromExtensionPage(sender) ? engineOn() : { ok: false },
  'popup:engine-off': (m, sender) => fromExtensionPage(sender) ? engineOff() : { ok: false },
  'popup:read-page': async (m, sender) => fromExtensionPage(sender) ? { ok: await contentReady(m.tabId) } : { ok: false },
  'popup:to-content': async (m, sender) => {
    if (!fromExtensionPage(sender) || !['cr:select-region', 'cr:clear-region', 'cr:highlight'].includes(m.action)) return { ok: false };
    if (!(await contentReady(m.tabId))) return { ok: false, error: 'The extension cannot read this page.' };
    return toContent(m.tabId, { type: m.action });
  },
};

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  const handler = HANDLERS[msg?.type];
  if (!handler) return false;
  Promise.resolve()
    .then(() => handler(msg, sender))
    .then(sendResponse, e => sendResponse({ ok: false, error: String(e?.message || e) }));
  return true;
});

chrome.commands.onCommand.addListener(async (command, tab) => {
  if (!tab?.id) return;
  if (command === 'toggle-monitoring') {
    if ((await getMonitored())[tab.id]) await stop(tab.id); else await start(tab.id);
  } else if (command === 'capture-now') {
    await captureNow(tab.id);
  }
});

chrome.tabs.onRemoved.addListener(async tabId => {
  if ((await getMonitored())[tabId]) await stop(tabId, 'The chart tab was closed.');
  await chrome.storage.session.remove(`tab:${tabId}`);
});

// A page that was read by a click (not a listed broker site) loses the reader when it reloads: read it again.
chrome.tabs.onUpdated.addListener(async (tabId, change) => {
  if (change.status !== 'complete' || !(await getMonitored())[tabId]) return;
  if (await contentReady(tabId)) {
    const s = await loadSettings();
    try { await toContent(tabId, { type: 'cr:monitor', on: true, captureSec: s.captureSec, showOutline: s.showOutline, showDrawings: s.showDrawings }); } catch { /* page busy */ }
  } else {
    const info = await tabInfo(tabId);
    info.state = 'needs-permission';
    info.note = 'The page reloaded and Chrome needs one click on the AI Chart Reader icon to read it again.';
    await saveTabInfo(tabId, info);
    await setBadge(tabId, 'needs-permission');
  }
});
