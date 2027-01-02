// AI Chart Reader page reader. Runs on chart pages (and their frames) to find where the chart is and to read the
// chart's own labels: symbol, timeframe, legend and price-scale text. It never reads form fields, cookies or
// storage of the page, never clicks and never types. The top page drives the capture; frames only report.
(() => {
  if (window.__aiChartReaderLoaded) return;
  window.__aiChartReaderLoaded = true;

  const TOP = window.top === window;
  const KEY = '__aiChartReader';
  const MIN_W = 240;
  const MIN_H = 150;
  const ACCOUNT_WORDS = /client\s*id|user\s*id|funds|margin|balance|p\s*&\s*l|holdings|positions|portfolio|e-?mail|@|pan\b|mobile/i;
  const NUMERIC = /^[+\-−]?[\d,]+(\.\d+)?$/;
  // The chart's own "data is late" badge, e.g. TradingView's "15 min delayed" without a real-time plan.
  const DELAYED = /\bdelay(ed)?\b/i;
  const COVER_SHARE = 0.12;
  const BOXES = '[role="dialog"],[role="alertdialog"],dialog[open],[aria-modal="true"],[data-dialog-name]';
  let overlayHost = null; // our own drawings over the chart (top page only)
  const QUERY_KEYS = ['symbol', 'tradingsymbol', 'tsym', 'sym', 'scrip', 'interval', 'resolution', 'tf', 'timeframe', 'period', 'exchange', 'segment'];

  const LIBRARIES = [
    { name: 'TradingView', sel: '.chart-container.active', conf: 0.95, axes: true },
    { name: 'TradingView', sel: '.chart-container', conf: 0.9, axes: true },
    { name: 'TradingView', sel: '.chart-markup-table', conf: 0.85, axes: true },
    { name: 'TradingView Lightweight Charts', sel: '.tv-lightweight-charts', conf: 0.85, axes: true },
    { name: 'ChartIQ', sel: '.ciq-chart-area, cq-context .chartContainer, .stx-holder', conf: 0.8, axes: true },
    { name: 'Highcharts', sel: '.highcharts-container', conf: 0.75, axes: true },
  ];

  // ---------------------------------------------------------------- geometry

  const area = r => (r ? r.w * r.h : 0);
  const shift = (r, dx, dy) => ({ x: r.x + dx, y: r.y + dy, w: r.w, h: r.h });
  const round = r => ({ x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.w), h: Math.round(r.h) });
  function rectOf(el) { const b = el.getBoundingClientRect(); return { x: b.left, y: b.top, w: b.width, h: b.height }; }
  function clip(r, vw, vh) {
    const x1 = Math.max(0, r.x), y1 = Math.max(0, r.y);
    const x2 = Math.min(vw, r.x + r.w), y2 = Math.min(vh, r.y + r.h);
    return x2 > x1 && y2 > y1 ? { x: x1, y: y1, w: x2 - x1, h: y2 - y1 } : null;
  }
  function shown(el) {
    const view = el.ownerDocument.defaultView;
    const cs = view.getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity || '1') > 0.05;
  }
  const clean = (s, n = 120) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const textOf = (el, n = 120) => (el ? clean(el.innerText || el.textContent, n) : '');

  // ---------------------------------------------------------------- finding the chart

  function detectIn(doc) {
    const view = doc.defaultView;
    const vw = view.innerWidth, vh = view.innerHeight;
    const out = [];
    const add = (el, library, conf, axes) => {
      if (!shown(el)) return;
      const r = rectOf(el);
      const c = clip(r, vw, vh);
      if (!c || c.w < MIN_W || c.h < MIN_H || area(c) < 0.5 * area(r)) return;
      out.push({ el, rect: c, local: c, library, conf, axes });
    };
    for (const lib of LIBRARIES) for (const el of doc.querySelectorAll(lib.sel)) add(el, lib.name, lib.conf, lib.axes);

    // Any other chart: the biggest canvas, grown to the box that also holds its price and time scales.
    const canvases = [...doc.querySelectorAll('canvas')]
      .map(c => ({ c, r: rectOf(c) }))
      .filter(o => o.r.w >= 200 && o.r.h >= 120 && shown(o.c))
      .sort((a, b) => area(b.r) - area(a.r));
    if (canvases.length) {
      const base = area(canvases[0].r);
      let el = canvases[0].c;
      for (let p = el.parentElement; p && p !== doc.body && p !== doc.documentElement; p = p.parentElement) {
        const pr = rectOf(p);
        if (area(pr) > 2.2 * base || area(pr) > 0.97 * vw * vh) break;
        el = p;
      }
      const many = el.querySelectorAll ? el.querySelectorAll('canvas').length : 1;
      add(el, 'Canvas chart', many > 1 ? 0.65 : 0.55, many > 1 ? null : false);
    }
    // SVG charts (their axis labels are page text, so the price scale can be read without OCR).
    const svgs = [...doc.querySelectorAll('svg')]
      .map(s => ({ s, r: rectOf(s) }))
      .filter(o => o.r.w >= MIN_W && o.r.h >= MIN_H && o.s.querySelectorAll('path,rect,line').length >= 20)
      .sort((a, b) => area(b.r) - area(a.r));
    if (svgs.length) add(svgs[0].s, 'SVG chart', 0.55, svgs[0].s.querySelectorAll('text').length >= 4 ? true : null);
    return out;
  }

  // Charts inside frames: same-site frames are read directly, other frames report through their own reader.
  const frameReports = new Map();
  function scanFrames(doc, offX, offY, depth, out) {
    if (depth > 3) return;
    for (const f of doc.querySelectorAll('iframe, frame')) {
      if (!shown(f)) continue;
      const r = rectOf(f);
      if (r.w < MIN_W || r.h < MIN_H) continue;
      const ox = offX + r.x + f.clientLeft, oy = offY + r.y + f.clientTop;
      let inner = null;
      try { inner = f.contentDocument; } catch { inner = null; }
      if (inner && inner.documentElement) {
        for (const c of detectIn(inner)) out.push({ ...c, rect: shift(c.rect, ox, oy), frame: 'same-site frame' });
        scanFrames(inner, ox, oy, depth + 1, out);
        continue;
      }
      const rep = frameReports.get(f.contentWindow);
      if (rep && Date.now() - rep.at < 15000 && rep.best) {
        out.push({ ...rep.best, el: f, rect: shift(rep.best.rect, ox, oy), frame: 'other-site frame', report: rep });
      } else if (/chart|tradingview|tvc|charting|widget/i.test(f.src || '')) {
        out.push({ el: f, rect: { x: ox, y: oy, w: r.w, h: r.h }, local: null, library: 'Chart frame', conf: 0.5, axes: null, frame: 'other-site frame' });
      }
    }
  }

  function pick(cands, vw, vh) {
    let best = null, bestScore = -1;
    for (const c of cands) {
      const r = clip(c.rect, vw, vh);
      if (!r || r.w < MIN_W || r.h < MIN_H) continue;
      const score = c.conf + 0.3 * Math.min(1, area(r) / (vw * vh));
      if (score > bestScore) { best = { ...c, rect: r }; bestScore = score; }
    }
    return best;
  }

  function requestReports(doc) {
    const frames = [...doc.querySelectorAll('iframe, frame')];
    for (const f of frames) {
      try { f.contentWindow?.postMessage({ [KEY]: 'request' }, '*'); } catch { /* gone */ }
    }
    return frames.length ? new Promise(r => setTimeout(r, 180)) : Promise.resolve();
  }

  // ---------------------------------------------------------------- reading the chart's own labels

  function firstText(doc, selectors, n = 60) {
    for (const sel of selectors) {
      let el = null;
      try { el = doc.querySelector(sel); } catch { el = null; }
      const t = textOf(el, n);
      if (t) return t;
    }
    return '';
  }

  function colourOf(el) {
    // Only clearly coloured text (not black, white or grey) is kept: that is how indicator values are shown.
    const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(el.ownerDocument.defaultView.getComputedStyle(el).color || '');
    if (!m) return null;
    const rgb = [Number(m[1]), Number(m[2]), Number(m[3])];
    return Math.max(...rgb) - Math.min(...rgb) >= 60 ? rgb : null;
  }

  function readTexts(doc, chartEl, local) {
    const texts = {
      symbol_text: firstText(doc, ['#header-toolbar-symbol-search', '[data-name="header-toolbar-symbol-search"]',
        'cq-chart-title-symbol', '.chart-title-symbol', '.stx-panel-title']),
      interval_text: firstText(doc, ['#header-toolbar-intervals button[aria-checked="true"]',
        '#header-toolbar-intervals [aria-pressed="true"]', '[data-name="header-toolbar-intervals"] [aria-checked="true"]',
        '#header-toolbar-intervals button', '[data-name="header-toolbar-intervals"] button', 'cq-menu.ciq-period cq-clickable', '.ciq-period'], 20),
      legend_title: '', legend_line: '', chart_texts: [], axis_labels: [], colored_texts: [],
    };
    let legend = null;
    try { legend = (chartEl && chartEl.querySelector && chartEl.querySelector('[data-name="legend-series-item"]')) || doc.querySelector('[data-name="legend-series-item"]'); } catch { legend = null; }
    if (legend) {
      texts.legend_title = [...legend.querySelectorAll('[data-name="legend-source-title"]')].map(e => textOf(e, 60)).filter(Boolean).join(' · ').slice(0, 120);
      texts.legend_line = textOf(legend, 240);
    }
    if (chartEl && local && chartEl.nodeType === 1 && chartEl.tagName !== 'IFRAME') {
      const walker = doc.createTreeWalker(chartEl, NodeFilter.SHOW_TEXT);
      const seen = new Set();
      const range = doc.createRange();
      let n = 0;
      for (let node = walker.nextNode(); node && n < 500; node = walker.nextNode(), n++) {
        const t = clean(node.nodeValue, 40);
        if (!t || ACCOUNT_WORDS.test(t)) continue;
        const parent = node.parentElement;
        if (!parent || parent.closest('input,textarea,select,[contenteditable],script,style,noscript')) continue;
        range.selectNodeContents(node);
        const b = range.getBoundingClientRect();
        if (!b.width || !b.height) continue;
        const cx = b.left + b.width / 2 - local.x, cy = b.top + b.height / 2 - local.y;
        if (cx < 0 || cy < 0 || cx > local.w || cy > local.h) continue;
        const colour = colourOf(parent);
        if (colour && texts.colored_texts.length < 40) {
          // Indicator legends print each value in the indicator's own colour (e.g. "EMA 20 close 24,150.2").
          const row = parent.closest('[data-name="legend-source-item"]') || parent.parentElement;
          const rowText = clean(row?.textContent || '', 80);
          texts.colored_texts.push({ text: t, color: colour, x: Math.round(cx), y: Math.round(cy), row: ACCOUNT_WORDS.test(rowText) ? '' : rowText });
        }
        if (NUMERIC.test(t) && texts.axis_labels.length < 60) texts.axis_labels.push({ text: t, x: Math.round(cx), y: Math.round(cy) });
        else if (!seen.has(t) && texts.chart_texts.length < 60) { seen.add(t); texts.chart_texts.push(t); }
      }
      range.detach?.();
    }
    texts.delay_text = delayBadge(doc, chartEl);
    return texts;
  }

  // A short label that says the chart's data is late. Looked for in the chart first, then in the page around it.
  function delayBadge(doc, chartEl) {
    for (const root of [chartEl && chartEl.nodeType === 1 && chartEl.tagName !== 'IFRAME' ? chartEl : null, doc.body]) {
      if (!root) continue;
      const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let n = 0;
      for (let node = walker.nextNode(); node && n < 4000; node = walker.nextNode(), n++) {
        const t = clean(node.nodeValue, 40);
        if (t && t.length <= 30 && DELAYED.test(t) && /\d|data|delayed$/i.test(t) && node.parentElement && shown(node.parentElement)) return t;
      }
    }
    return '';
  }

  // Something on top of the chart that is not part of it (a site's sign-up or ad-blocker box, a menu, a panel): the
  // picture would show it instead of candles. Points across the chart are tested for what is on top there.
  // A broker's chart often lives in a frame, and its boxes (Dhan's Symbol Search, seen live on 29 Dec 2026) open inside that
  // frame, so every page from the chart up to the top one is looked at; a frame of another site looks for itself.
  function coverOf(region, best) {
    if (!best || !best.el || !region) return null;
    const found = [];
    try {
      let el = best.el;
      if (best.report) { if (best.report.covered) found.push(best.report.covered); }
      else {
        for (let area = best.local; el.ownerDocument !== document; ) {
          if (area) found.push(coverIn(el.ownerDocument, area, el));
          const f = el.ownerDocument.defaultView.frameElement;
          const r = rectOf(f);
          area = area && clip(shift(area, r.x + f.clientLeft, r.y + f.clientTop), f.ownerDocument.defaultView.innerWidth, f.ownerDocument.defaultView.innerHeight);
          el = f;
        }
      }
      while (el.ownerDocument !== document) el = el.ownerDocument.defaultView.frameElement;
      found.push(coverIn(document, region, el));
    } catch { /* a frame went away while it was looked at */ }
    return found.sort((a, b) => b.share - a.share)[0] || null;
  }

  function coverIn(doc, region, host) {
    let n = 0, hit = 0, what = null;
    for (let i = 0; i < 8; i++) {
      for (let j = 0; j < 6; j++) {
        const t = doc.elementFromPoint(region.x + region.w * (0.04 + 0.92 * i / 7), region.y + region.h * (0.06 + 0.88 * j / 5));
        n++;
        if (!t || t === host || host.contains(t) || t.contains(host) || (overlayHost && (t === overlayHost || overlayHost.contains(t)))) continue;
        hit++;
        if (!what) {
          what = t.closest(BOXES) ? 'a dialog box'
            : t.closest('[role="menu"],[role="listbox"],[role="tooltip"]') ? 'a menu' : 'another part of the page';
        }
      }
    }
    if (what === 'another part of the page') {
      // A sign-up or message box usually lies on a see-through backdrop over the whole page: name the box, not the backdrop.
      const dialog = [...doc.querySelectorAll(BOXES)].find(shown);
      if (dialog) what = 'a dialog box';
      else if (hit / n >= 0.9) what = 'a box over the whole page (a sign-in, ad-blocker or message window)';
    }
    return { share: Math.round(100 * hit / n) / 100, what, blocks: hit / n >= COVER_SHARE };
  }

  // What a frame of another site says about itself is only a hint from that page: keep a number and one of our own words.
  const COVER_WORDS = ['a dialog box', 'a menu', 'another part of the page', 'a box over the whole page (a sign-in, ad-blocker or message window)'];
  function coverReport(c) {
    const share = Number(c?.share);
    return share > 0 && share <= 1 ? { share, what: COVER_WORDS.includes(c.what) ? c.what : null, blocks: share >= COVER_SHARE } : null;
  }

  function pageInfo() {
    const query = {};
    const params = new URLSearchParams(location.search);
    for (const k of QUERY_KEYS) if (params.get(k)) query[k] = params.get(k).slice(0, 60);
    return { host: location.hostname, path: location.pathname.slice(0, 200), query, title: clean(document.title, 160) };
  }

  // ---------------------------------------------------------------- mouse pointer (the legend shows the candle under it)

  let pointer = { x: -1, y: -1, at: 0 };
  window.addEventListener('mousemove', e => { pointer = { x: e.clientX, y: e.clientY, at: Date.now() }; }, { passive: true, capture: true });
  const pointerIn = r => !!r && Date.now() - pointer.at < 20000 && pointer.x >= r.x && pointer.y >= r.y && pointer.x <= r.x + r.w && pointer.y <= r.y + r.h;

  // ---------------------------------------------------------------- frames answer the page above them

  window.addEventListener('message', async ev => {
    const data = ev.data;
    if (!data || typeof data !== 'object' || !data[KEY]) return;
    if (data[KEY] === 'report') {
      const frame = [...document.querySelectorAll('iframe, frame')].find(f => f.contentWindow === ev.source);
      if (frame) frameReports.set(ev.source, { at: Date.now(), best: data.best, texts: data.texts, covered: coverReport(data.covered), pointerOver: !!data.pointerOver });
      return;
    }
    if (data[KEY] === 'request' && !TOP && ev.source === window.parent) {
      await requestReports(document);
      const cands = detectIn(document);
      scanFrames(document, 0, 0, 0, cands);
      const best = pick(cands, innerWidth, innerHeight);
      let texts = null;
      if (best) texts = best.report ? best.report.texts : readTexts(best.el.ownerDocument, best.el, best.local);
      window.parent.postMessage({
        [KEY]: 'report',
        best: best && { rect: round(best.rect), library: best.library, conf: best.conf, axes: best.axes },
        texts, covered: best ? coverOf(best.rect, best) : null, pointerOver: pointerIn(best?.rect) || !!best?.report?.pointerOver,
      }, '*');
    }
  });

  if (!TOP) return; // Everything below runs on the top page only.

  // ---------------------------------------------------------------- one full reading of the page

  async function savedRegion() {
    const { regions = {} } = await chrome.storage.local.get('regions');
    return regions[location.hostname] || null;
  }

  async function scanPage() {
    await requestReports(document);
    const vw = innerWidth, vh = innerHeight;
    const cands = detectIn(document);
    scanFrames(document, 0, 0, 0, cands);
    const best = pick(cands, vw, vh);
    const manual = await savedRegion();
    let texts = { symbol_text: '', interval_text: '', legend_title: '', legend_line: '', chart_texts: [], axis_labels: [] };
    if (best) texts = best.report ? (best.report.texts || texts) : readTexts(best.el.ownerDocument, best.el, best.local);
    if (!texts.symbol_text && !texts.interval_text) {
      const top = readTexts(document, null, null);
      texts.symbol_text = top.symbol_text;
      texts.interval_text = top.interval_text;
    }
    let region = null, chart;
    if (manual) {
      region = clip({ x: manual.fx * vw, y: manual.fy * vh, w: manual.fw * vw, h: manual.fh * vh }, vw, vh);
      chart = { library: 'Your selected area', method: 'manual', confidence: 1, includes_axes: null, candidates: cands.length, detected: best ? best.library : null };
      if (best && region) {
        // Price-scale labels are measured from the detected chart; drop them when the selection is elsewhere.
        const overlap = clip({ x: Math.max(region.x, best.rect.x), y: Math.max(region.y, best.rect.y), w: Math.min(region.x + region.w, best.rect.x + best.rect.w) - Math.max(region.x, best.rect.x), h: Math.min(region.y + region.h, best.rect.y + best.rect.h) - Math.max(region.y, best.rect.y) }, vw, vh);
        if (!overlap || area(overlap) < 0.8 * area(best.rect)) texts.axis_labels = [];
      }
    } else if (best) {
      region = best.rect;
      chart = { library: best.library, method: 'auto', confidence: best.conf, includes_axes: best.axes, candidates: cands.length, frame: best.frame || 'page' };
    } else {
      chart = { library: null, method: 'none', confidence: 0, includes_axes: null, candidates: 0 };
    }
    const reportPointer = cands.some(c => c.report?.pointerOver);
    return {
      ok: true, region: region && round(region), chart, texts, page: pageInfo(),
      covered: best && region ? coverOf(region, best) : null,
      viewport: { w: vw, h: vh, dpr: devicePixelRatio }, visibility: document.visibilityState,
      pointerOverChart: pointerIn(region) || reportPointer,
    };
  }

  // ---------------------------------------------------------------- overlay (never blocks the chart; hidden for captures)

  let box = null, tag = null, canvas = null, bar = null;
  let outlineOn = false, flashUntil = 0, lastRegion = null, lastState = null;
  // After Reload in chrome://extensions the old copy of this script lives on in the open page, cut off from the extension.
  // Its drawings stayed on the chart, got into the new copy's pictures and were read as the chart (seen live on Dhan,
  // 29 Dec 2026). So a copy that is cut off takes its drawings away and stays quiet, and before every picture whatever
  // another copy left is removed.
  let retired = false;
  const cutOff = () => { try { return !chrome.runtime?.id; } catch { return true; } };
  function retire() {
    setMonitoring(false);
    retired = true; overlayData = null; stale = false;
    if (overlayHost) overlayHost.remove();
  }
  function removeLeftovers() {
    for (const n of document.querySelectorAll('[data-ai-chart-reader="overlay"]')) if (n !== overlayHost) n.remove();
  }
  function ensureOverlay() {
    if (overlayHost && overlayHost.isConnected) return;
    overlayHost = document.createElement('div');
    overlayHost.setAttribute('data-ai-chart-reader', 'overlay');
    Object.assign(overlayHost.style, { position: 'fixed', left: '0', top: '0', width: '0', height: '0', zIndex: '2147483646', pointerEvents: 'none' });
    const root = overlayHost.attachShadow({ mode: 'closed' });
    const style = document.createElement('style');
    style.textContent = `.box{position:fixed;border:2px dashed #22c55e;border-radius:4px;pointer-events:none;box-sizing:border-box;display:none}
      .box.flash{border:3px solid #22c55e;box-shadow:0 0 0 9999px rgba(2,6,12,.35)}
      .box.paused{border-color:#64748b}.box.problem{border-color:#ef4444}
      .tag{position:fixed;display:none;font:600 11px/18px "Segoe UI",system-ui,sans-serif;background:rgba(11,15,20,.92);color:#d7dee8;padding:0 7px;border-radius:4px;pointer-events:none;white-space:nowrap;max-width:60vw;overflow:hidden;text-overflow:ellipsis}
      .draw{position:fixed;display:none;pointer-events:none}
      .bar{position:fixed;display:none;pointer-events:auto;font:600 10px/18px "Segoe UI",system-ui,sans-serif;background:rgba(11,15,20,.9);border:1px solid #1f2a37;border-radius:6px;padding:1px 2px;white-space:nowrap;color:#d7dee8}
      .bar button{font:inherit;color:#d7dee8;background:transparent;border:0;border-radius:4px;padding:0 5px;cursor:pointer}
      .bar button:hover{background:#1f2a37}.bar button.off{color:#64748b;text-decoration:line-through}
      .bar .trend{background:#1e3a5f;color:#dbeafe;margin:0 3px}.bar .trend.up{background:#15803d;color:#fff}.bar .trend.down{background:#b91c1c;color:#fff}.bar .trend.sideways{background:#475569;color:#fff}
      .bar .state{color:#fcd34d;padding:0 5px}
      .bar .verdict{font-weight:700;padding:0 7px;border-radius:3px;margin-right:4px}
      .bar .verdict.buy{background:#15803d;color:#fff}.bar .verdict.sell{background:#b91c1c;color:#fff}.bar .verdict.none{background:#334155;color:#e2e8f0}`;
    box = document.createElement('div'); box.className = 'box';
    tag = document.createElement('div'); tag.className = 'tag';
    canvas = document.createElement('canvas'); canvas.className = 'draw';
    bar = document.createElement('div'); bar.className = 'bar';
    bar.setAttribute('data-ai-chart-reader', 'drawings-toolbar');
    root.append(style, box, tag, canvas, bar);
    document.documentElement.appendChild(overlayHost);
  }
  function drawOverlay() {
    if (retired) return;
    ensureOverlay();
    const flashing = Date.now() < flashUntil;
    const r = lastRegion;
    const show = !!r && (outlineOn || flashing);
    box.style.display = tag.style.display = show ? 'block' : 'none';
    if (!show) { paintDrawings(); return; }
    Object.assign(box.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
    box.className = `box${flashing ? ' flash' : ''}${lastState === 'paused' ? ' paused' : ''}${['error', 'needs-permission'].includes(lastState) ? ' problem' : ''}`;
    tag.style.left = `${r.x + 6}px`;
    tag.style.top = `${r.y >= 22 ? r.y - 21 : r.y + 4}px`;
    tag.textContent = tagText;
    paintDrawings();
  }
  let tagText = 'AI Chart Reader';

  // ---------------------------------------------------------------- drawings over the chart (Phase 5)
  // Shapes from the engine in page pixels of the chart area (background.js turns them so). They are drawn only while
  // the chart on screen still matches the picture they were read from: a scroll, zoom or drag of the chart hides them
  // until the next picture has been read. The canvas never takes a click; only the small toolbar does, and its clicks
  // never reach the page.
  const LAYER_NAMES = { verdict: 'Plan', levels: 'Levels', zones: 'Zones', trendlines: 'Lines', channels: 'Channels', pitchfork: 'Fork',
    fibonacci: 'Fib', patterns: 'Patterns', harmonics: 'Harmonics', htf: 'Higher TF', signals: 'Traps', oi: 'OI walls' };
  let drawingsOn = true, drawingsShown = true, overlayData = null, stale = false, staleWhy = '';
  const hiddenLayers = new Set();
  let trendMode = false;                                        // the Trendlines button: only its lines are drawn while it is on
  chrome.storage.local.get('overlayLayers').then(({ overlayLayers = [] }) => {
    for (const k of overlayLayers) hiddenLayers.add(k);
    paintDrawings();
  }).catch(() => {});
  chrome.storage.local.get('trendMode').then(x => { trendMode = !!x.trendMode; paintDrawings(); }).catch(() => {});
  chrome.storage.onChanged.addListener((c, area) => { if (area === 'local' && c.trendMode && !retired) { trendMode = !!c.trendMode.newValue; if (trendMode) drawingsShown = true; paintDrawings(); } });
  const saveLayers = () => chrome.storage.local.set({ overlayLayers: [...hiddenLayers] }).catch(() => {});

  function applyOverlay(o) {
    if (!o) return;
    if (o.off) { drawingsOn = false; overlayData = null; stale = false; paintDrawings(); return; }
    drawingsOn = true;
    if (o.stale) { stale = true; staleWhy = o.why || 'updating'; } else { overlayData = o; stale = false; staleWhy = ''; }
    paintDrawings();
  }

  let taken = [];                                               // label places of this painting, so trendline labels do not cover each other
  function label(g, text, x, y, colour) {
    const w = g.measureText(text).width + 6;
    if (trendMode) {
      for (let k = 0; k < 8 && taken.some(q => Math.abs(q.y - y) < 14 && q.x < x + w && x < q.x + q.w); k++) y += 14;
      taken.push({ x, y, w });
    }
    g.fillStyle = 'rgba(11,15,20,.78)'; g.fillRect(x, y - 7, w, 14);
    g.fillStyle = colour; g.fillText(text, x + 3, y);
  }

  function paintDrawings() {
    if (!canvas || retired) return;
    const r = lastRegion, o = overlayData;
    const fits = !!(r && o && o.size && Math.abs(o.size.w - r.w) <= 2 && Math.abs(o.size.h - r.h) <= 2);
    const show = drawingsOn && drawingsShown && fits && !stale && document.visibilityState === 'visible';
    canvas.style.display = show ? 'block' : 'none';
    paintBar(!!(r && drawingsOn && (o || stale)));
    if (!show) return;
    const dpr = devicePixelRatio || 1;
    Object.assign(canvas.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
    canvas.width = Math.max(1, Math.round(r.w * dpr)); canvas.height = Math.max(1, Math.round(r.h * dpr));
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, r.w, r.h);
    g.font = '10px "Segoe UI", system-ui, sans-serif'; g.textBaseline = 'middle';
    taken = [];
    for (const s of o.shapes) {
      if (trendMode ? s.layer !== 'tl' : s.layer === 'tl' || hiddenLayers.has(s.layer)) continue;
      g.strokeStyle = s.color; g.lineWidth = s.layer === 'htf' ? 2 : 1.4; g.setLineDash(s.dash || []);
      if (s.type === 'rect') {
        g.fillStyle = s.fill; g.fillRect(s.x, s.y, s.w, s.h); g.strokeRect(s.x, s.y, s.w, s.h);
        g.setLineDash([]);
        if (s.label) label(g, s.label, s.x + 4, s.y + s.h / 2, s.color);
      } else if (s.type === 'seg') {
        g.beginPath(); g.moveTo(s.x1, s.y1); g.lineTo(s.x2, s.y2); g.stroke(); g.setLineDash([]);
        if (s.label) label(g, s.label, Math.max(0, Math.min(s.x2, r.w) - g.measureText(s.label).width - 10), s.y2 - 8, s.color);
      } else if (s.type === 'poly' && s.points.length > 1) {
        g.beginPath(); g.moveTo(s.points[0].x, s.points[0].y);
        for (const q of s.points.slice(1)) g.lineTo(q.x, q.y);
        g.stroke(); g.setLineDash([]);
        for (const q of s.points) if (q.label) label(g, q.label, q.x - 5, q.y - 10, s.color);
        const e = s.points[s.points.length - 1];
        if (s.label) label(g, s.label, Math.max(0, Math.min(e.x, r.w) - g.measureText(s.label).width - 10), e.y - 8, s.color);
      }
    }
  }

  function button(text, title, off, onPress) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = text; b.title = title;
    if (off) b.className = 'off';
    b.addEventListener('pointerdown', e => { e.stopPropagation(); }, true);
    b.addEventListener('click', e => { e.preventDefault(); e.stopPropagation(); onPress(); });
    return b;
  }

  function paintBar(on) {
    if (!bar) return;
    bar.style.display = on ? 'block' : 'none';
    if (!on) return;
    const r = lastRegion, o = overlayData;
    bar.replaceChildren();
    if (stale) { const st = document.createElement('span'); st.className = 'state'; st.textContent = 'updating…'; bar.append(st); }
    // The one verdict first: STRONG BUY / STRONG SELL / NO TRADE (engine/verdict.py). It takes no click.
    const call = o?.verdict?.call;
    if (call && !stale) {
      const v = document.createElement('span');
      v.className = 'verdict ' + (call === 'STRONG BUY' ? 'buy' : call === 'STRONG SELL' ? 'sell' : 'none');
      v.textContent = call;
      bar.append(v);
    }
    if (o?.writers && !stale) {
      const w = document.createElement('span');
      w.className = 'state'; w.textContent = `${o.writers.buildup} · ${o.writers.side.toLowerCase()} (watch-only)`;
      bar.append(w);
    }
    if (o?.trend) {
      const arrow = { UP: '▲', DOWN: '▼', SIDEWAYS: '◆' }[o.trend.word];
      const t = button(trendMode ? `Trendlines: ${arrow} ${o.trend.word}${o.trend.strong ? ' (strong)' : ''} ✕` : 'Trendlines',
        trendMode ? [`Direction ${o.trend.word}`, ...o.trend.lines, 'Press to go back to the other drawings.'].filter(Boolean).join('\n')
          : 'Every trendline, support, resistance and the direction', false,
        () => { trendMode = !trendMode; chrome.storage.local.set({ trendMode }).catch(() => {}); paintDrawings(); });
      t.className = `trend ${trendMode ? o.trend.word.toLowerCase() : ''}`;
      bar.append(t);
    }
    for (const [id, name] of trendMode && o?.trend ? [] : Object.entries(LAYER_NAMES)) {
      const n = (o?.counts || {})[id] || 0;
      if (!n) continue;
      bar.append(button(`${name} ${n}`, `${hiddenLayers.has(id) ? 'Show' : 'Hide'} ${name}`, hiddenLayers.has(id), () => {
        if (hiddenLayers.has(id)) hiddenLayers.delete(id); else hiddenLayers.add(id);
        saveLayers(); paintDrawings();
      }));
    }
    bar.append(button('⚙', 'Open the captures page: calibration, the full guide and every drawing', false,
      () => { chrome.runtime.sendMessage({ type: 'content:open-viewer' }).catch(() => {}); }));
    // The on/off switch is always last, at the chart's right edge.
    bar.append(button(drawingsShown ? 'AI ◉' : 'AI ○', drawingsShown ? 'Hide all drawings' : 'Show the drawings', !drawingsShown,
      () => { drawingsShown = !drawingsShown; paintDrawings(); }));
    bar.title = [stale ? `Hidden: ${staleWhy}.` : null, o?.alignment, ...(o?.guide || []), o?.tested].filter(Boolean).join('\n');
    bar.style.left = 'auto';
    bar.style.right = `${Math.max(0, innerWidth - (r.x + r.w)) + 4}px`;
    bar.style.top = `${r.y >= 26 ? r.y - 24 : r.y + 4}px`;
  }

  // The user moving the chart (wheel, drag, keys, page scroll or resize) makes the drawings wrong until the next picture.
  let downAt = null;
  const ours = e => !!overlayHost && typeof e.composedPath === 'function' && e.composedPath().includes(overlayHost);
  const insideChart = (x, y) => !!lastRegion && x >= lastRegion.x && y >= lastRegion.y && x <= lastRegion.x + lastRegion.w && y <= lastRegion.y + lastRegion.h;
  // Every move is counted: a reading that began before the last move belongs to the old view and is not drawn.
  let moves = 0, movesRead = 0;
  function moved(why) {
    moves++;
    if (!overlayData || stale) return;
    stale = true; staleWhy = why;
    paintDrawings();
    if (monitoring) { clearTimeout(window.__aiCrMoved); window.__aiCrMoved = setTimeout(() => tick('meta'), 900); }
  }
  addEventListener('wheel', e => { if (!ours(e) && insideChart(e.clientX, e.clientY)) moved('the chart was scrolled or zoomed'); }, { passive: true, capture: true });
  addEventListener('pointerdown', e => { downAt = !ours(e) && insideChart(e.clientX, e.clientY) ? { x: e.clientX, y: e.clientY } : null; }, { passive: true, capture: true });
  addEventListener('pointerup', e => {
    if (downAt && Math.abs(e.clientX - downAt.x) + Math.abs(e.clientY - downAt.y) > 4) moved('the chart was dragged');
    downAt = null;
  }, { passive: true, capture: true });
  addEventListener('keydown', e => { if (/^(Arrow|Page|Home|End)|^[+\-=]$/.test(e.key) && !ours(e)) moved('the chart may have moved'); }, { passive: true, capture: true });
  addEventListener('scroll', () => moved('the page scrolled'), { passive: true, capture: true });
  // Hidden for the picture. The toolbar above the chart is outside the picture and stays, so a click on it is never lost.
  const setOverlayVisible = on => {
    if (!overlayHost) return;
    if (bar) bar.style.visibility = on || (lastRegion && lastRegion.y >= 26) ? 'visible' : 'hidden';
    overlayHost.style.visibility = on ? 'visible' : 'hidden';
  };
  // Wait until the hidden drawings have really left the screen: two painted frames. A busy PC can take longer than a
  // fixed 120 ms (the old race), and a picture taken too early carried the drawings, which then never matched the clean
  // screen again (seen in the Phase 11 full test run). The cap is only for a tab that stops painting.
  const repaint = () => new Promise(resolve => {
    let done = false;
    const finish = () => { if (!done) { done = true; resolve(); } };
    requestAnimationFrame(() => requestAnimationFrame(finish));
    setTimeout(finish, 1000);
  });

  // ---------------------------------------------------------------- monitoring loop

  let monitoring = false, captureSec = 5, timer = null, watchTimer = null, busy = false, lastSig = '';
  function setMonitoring(on, sec, outline) {
    monitoring = !!on;
    captureSec = Math.max(3, Number(sec) || 5);
    outlineOn = monitoring && outline !== false;
    clearInterval(timer); clearInterval(watchTimer);
    timer = watchTimer = null;
    if (monitoring) {
      timer = setInterval(() => tick('timer'), captureSec * 1000);
      watchTimer = setInterval(watchLabels, 1000);
    }
    drawOverlay();
  }

  // A new symbol or timeframe is sent at once instead of waiting for the next timer.
  function quickSignature() {
    const t = readTexts(document, null, null);
    const legend = textOf(document.querySelector('[data-name="legend-source-title"]'), 60);
    return [t.symbol_text, t.interval_text, legend, location.pathname, document.title.replace(/[-+]?[\d,]+(\.\d+)?%?|[▲▼]/g, '')].join('|');
  }
  let watchPending = null;
  function watchLabels() {
    if (cutOff()) { retire(); return; }
    if (!monitoring || document.visibilityState !== 'visible') return;
    const sig = quickSignature();
    if (lastSig && sig !== lastSig && !watchPending) {
      watchPending = setTimeout(() => { watchPending = null; tick('meta'); }, 700); // let the chart redraw first
    }
    lastSig = sig;
  }

  async function tick(reason) {
    if (busy) return { ok: false, busy: true };
    busy = true;
    try {
      movesRead = moves;
      const scan = await scanPage();
      lastRegion = scan.region;
      const capturing = scan.visibility === 'visible' && !!scan.region;
      if (capturing) { removeLeftovers(); setOverlayVisible(false); await repaint(); }
      let res;
      try { res = await chrome.runtime.sendMessage({ type: 'tick', reason, ...scan }); }
      finally { setOverlayVisible(true); }
      if (res && res.monitoring === false && reason !== 'manual') setMonitoring(false);
      lastState = res?.state || null;
      if (res && 'overlay' in res) applyOverlay(res.overlay && !res.overlay.off && moves !== movesRead ? { stale: true, why: 'the chart was moved' } : res.overlay);
      tagText = res?.state === 'capturing' ? `AI Chart Reader · watching${scan.chart?.library ? ` · ${scan.chart.library}` : ''}`
        : `AI Chart Reader · ${res?.state || 'idle'}`;
      drawOverlay();
      return res;
    } catch (e) {
      if (cutOff() || /context invalidated|Extension context/i.test(String(e))) retire();
      return { ok: false, error: String(e?.message || e) };
    } finally {
      busy = false;
    }
  }

  document.addEventListener('visibilitychange', () => {
    if (monitoring) tick(document.visibilityState === 'visible' ? 'visible' : 'hidden');
  });
  window.addEventListener('resize', () => {
    moved('the window was resized');
    if (monitoring) { clearTimeout(window.__aiCrResize); window.__aiCrResize = setTimeout(() => tick('meta'), 800); }
  });

  // ---------------------------------------------------------------- drag to select the chart by hand

  function selectRegion() {
    return new Promise(resolve => {
      const host = document.createElement('div');
      host.setAttribute('data-ai-chart-reader', 'select');
      Object.assign(host.style, { position: 'fixed', inset: '0', zIndex: '2147483647', cursor: 'crosshair' });
      const root = host.attachShadow({ mode: 'closed' });
      const style = document.createElement('style');
      style.textContent = `.shade{position:fixed;inset:0;background:rgba(2,6,12,.35)}
        .sel{position:fixed;border:2px solid #22c55e;background:rgba(34,197,94,.10);display:none}
        .hint{position:fixed;left:50%;top:14px;transform:translateX(-50%);font:600 13px/1.5 "Segoe UI",system-ui,sans-serif;background:#0b0f14;color:#d7dee8;padding:8px 14px;border-radius:8px;border:1px solid #1f2a37;max-width:80vw;text-align:center}`;
      const shade = document.createElement('div'); shade.className = 'shade';
      const sel = document.createElement('div'); sel.className = 'sel';
      const hint = document.createElement('div'); hint.className = 'hint';
      hint.textContent = 'Drag around the chart. Include the price scale on the right and the dates at the bottom. Esc cancels.';
      root.append(style, shade, sel, hint);
      document.documentElement.appendChild(host);
      let start = null;
      const done = value => { host.remove(); removeEventListener('keydown', onKey, true); resolve(value); };
      const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(null); } };
      addEventListener('keydown', onKey, true);
      const rectFrom = e => ({ x: Math.min(start.x, e.clientX), y: Math.min(start.y, e.clientY), w: Math.abs(e.clientX - start.x), h: Math.abs(e.clientY - start.y) });
      host.addEventListener('mousedown', e => { e.preventDefault(); e.stopPropagation(); start = { x: e.clientX, y: e.clientY }; });
      host.addEventListener('mousemove', e => {
        if (!start) return;
        e.preventDefault();
        const r = rectFrom(e);
        Object.assign(sel.style, { display: 'block', left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
      });
      host.addEventListener('mouseup', async e => {
        if (!start) return;
        e.preventDefault(); e.stopPropagation();
        const r = rectFrom(e);
        start = null;
        if (r.w < MIN_W || r.h < MIN_H) { hint.textContent = `Too small (${Math.round(r.w)}×${Math.round(r.h)}). Drag a box at least ${MIN_W}×${MIN_H} around the chart, or Esc.`; sel.style.display = 'none'; return; }
        const vw = innerWidth, vh = innerHeight;
        const { regions = {} } = await chrome.storage.local.get('regions');
        regions[location.hostname] = { fx: r.x / vw, fy: r.y / vh, fw: r.w / vw, fh: r.h / vh, savedAt: new Date().toISOString() };
        await chrome.storage.local.set({ regions });
        done(r);
      });
    });
  }

  async function flash(note) {
    const scan = await scanPage();
    lastRegion = scan.region;
    tagText = scan.region ? `Detected: ${scan.chart.library} · ${scan.region.w}×${scan.region.h}${note ? ` · ${note}` : ''}` : 'AI Chart Reader: no chart found';
    flashUntil = Date.now() + 2600;
    drawOverlay();
    setTimeout(drawOverlay, 2700);
    return scan;
  }

  // ---------------------------------------------------------------- messages from the extension

  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (sender.id !== chrome.runtime.id || !msg || typeof msg.type !== 'string') return false;
    const reply = p => { Promise.resolve(p).then(sendResponse, e => sendResponse({ ok: false, error: String(e?.message || e) })); return true; };
    switch (msg.type) {
      case 'cr:ping': sendResponse({ ok: true, top: true }); return false;
      case 'cr:describe': return reply(scanPage().then(s => ({ ...s, monitoring })));
      case 'cr:monitor':
        drawingsOn = msg.showDrawings !== false;
        setMonitoring(msg.on, msg.captureSec, msg.showOutline); lastSig = monitoring ? quickSignature() : '';
        if (!monitoring) { overlayData = null; stale = false; paintDrawings(); }
        sendResponse({ ok: true }); return false;
      case 'cr:overlay': if (moves === movesRead) applyOverlay(msg.overlay); sendResponse({ ok: true }); return false;
      case 'cr:tick-now': return reply(tick(msg.reason || 'manual'));
      case 'cr:highlight': return reply(flash());
      case 'cr:select-region':
        selectRegion().then(r => (r ? (monitoring ? tick('meta') : flash('saved for this site')) : null));
        sendResponse({ ok: true, started: true });
        return false;
      case 'cr:clear-region':
        return reply(chrome.storage.local.get('regions').then(async ({ regions = {} }) => {
          delete regions[location.hostname];
          await chrome.storage.local.set({ regions });
          return monitoring ? tick('meta') : flash('automatic detection');
        }));
      default: return false;
    }
  });

  chrome.runtime.sendMessage({ type: 'content:hello' }).then(r => {
    if (r?.monitoring) { drawingsOn = r.showDrawings !== false; setMonitoring(true, r.captureSec, r.showOutline); lastSig = quickSignature(); tick('reload'); }
  }).catch(() => { /* extension reloading */ });
})();
