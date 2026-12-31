// What is drawn over the broker's chart (Phase 5). Pure functions, tested with node --test.
// The engine sends shapes in the picture's own pixels; the picture is the chart area, so they turn into page pixels
// by the ratio of the chart area on screen to the picture. Drawings are shown only while the screen still matches the
// picture they were read from: a ticking candle is fine, a scroll, a zoom or a new candle (a big change) is not.
import { changedPct, classify } from './frame_diff.js';

export const LAYERS = ['verdict', 'levels', 'zones', 'trendlines', 'channels', 'pitchfork', 'fibonacci', 'patterns', 'harmonics', 'htf', 'signals', 'oi', 'tl'];
const CALLS = ['STRONG BUY', 'STRONG SELL', 'NO TRADE'];
const BUILDUPS = ['CALL BUILDUP HEAVY', 'PUT BUILDUP HEAVY', 'BOTH SIDES BUILT', 'BOTH SIDES CUT'];
const SAFE_COLOUR = /^(#[0-9a-f]{3,8}|rgba?\([\d\s.,]+\)|transparent)$/i;

export function fresh(frameThumb, nowThumb, s) {
  const pct = changedPct(frameThumb, nowThumb);
  if (pct === null) return { fresh: false, pct, why: 'the picture behind the drawings is not the one on screen' };
  const level = classify(pct, s);
  return level === 'major'
    ? { fresh: false, pct, why: 'the chart moved, zoomed or started a new candle since the picture that was read' }
    : { fresh: true, pct, why: 'the chart on screen still matches the picture that was read' };
}

const num = v => (Number.isFinite(Number(v)) ? Number(v) : 0);
const colour = (c, fallback) => (typeof c === 'string' && SAFE_COLOUR.test(c.trim()) ? c.trim() : fallback);

export function toPage(payload, region) {
  if (!payload || !payload.size || !(payload.size.w > 0) || !(payload.size.h > 0) || !region || !(region.w > 0)) return null;
  const sx = region.w / payload.size.w;
  const sy = region.h / payload.size.h;
  const X = v => Math.round(num(v) * sx * 10) / 10;
  const Y = v => Math.round(num(v) * sy * 10) / 10;
  const shapes = [];
  for (const s of (payload.shapes || []).slice(0, 400)) {
    if (!s || !LAYERS.includes(s.layer)) continue;
    const base = {
      layer: s.layer, color: colour(s.color, '#e5e7eb'),
      dash: Array.isArray(s.dash) ? s.dash.slice(0, 4).map(num) : [],
      label: s.label ? String(s.label).slice(0, 80) : null,
    };
    if (s.type === 'rect') {
      shapes.push({ ...base, type: 'rect', x: X(Math.min(num(s.x1), num(s.x2))), y: Y(Math.min(num(s.y1), num(s.y2))),
        w: X(Math.abs(num(s.x2) - num(s.x1))), h: Math.max(1, Y(Math.abs(num(s.y2) - num(s.y1)))),
        fill: colour(s.fill, 'transparent') });
    } else if (s.type === 'seg') {
      shapes.push({ ...base, type: 'seg', x1: X(s.x1), y1: Y(s.y1), x2: X(s.x2), y2: Y(s.y2) });
    } else if (s.type === 'poly') {
      shapes.push({ ...base, type: 'poly',
        points: (s.points || []).slice(0, 200).map(p => ({ x: X(p.x), y: Y(p.y), label: p.label ? String(p.label).slice(0, 3) : null })) });
    }
  }
  const counts = {};
  for (const s of shapes) counts[s.layer] = (counts[s.layer] || 0) + 1;
  return {
    shapes, counts, size: { w: region.w, h: region.h }, frameId: payload.frame_id ?? null,
    guide: (payload.guide || []).slice(0, 5).map(String), alignment: payload.alignment ? String(payload.alignment) : null,
    tested: payload.tested ? String(payload.tested) : null, matched: !!payload.matched,
    // for the bar: the one verdict, and which side option writers build (an index or crude oil chart only)
    verdict: CALLS.includes(payload.verdict?.call) ? { call: payload.verdict.call } : null,
    // the Trendlines button: the direction and the lines of its tooltip
    trend: ['UP', 'DOWN', 'SIDEWAYS'].includes(payload.trend?.word) ? { word: payload.trend.word, strong: !!payload.trend.strong,
      lines: (payload.trend.lines || []).slice(0, 4).map(x => String(x).slice(0, 240)) } : null,
    writers: BUILDUPS.includes(payload.writers?.buildup) ? { buildup: payload.writers.buildup, side: String(payload.writers.side || '').slice(0, 10) } : null,
  };
}

// Keeps the grey copies of the last few pictures sent, by frame id, so a later reading can be checked against the screen.
export function remember(map, frameId, thumbB64, keep = 4) {
  const next = { ...(map || {}), [String(frameId)]: thumbB64 };
  const ids = Object.keys(next).sort((a, b) => Number(a) - Number(b));
  for (const id of ids.slice(0, Math.max(0, ids.length - keep))) delete next[id];
  return next;
}
