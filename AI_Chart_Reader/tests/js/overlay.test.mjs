// node --test tests/js   (what is drawn over the broker's chart: page pixels and when drawings are still true)
import test from 'node:test';
import assert from 'node:assert/strict';
import { fresh, toPage, remember, LAYERS } from '../../extension/lib/overlay.js';
import { THUMB_W, THUMB_H } from '../../extension/lib/frame_diff.js';
import { cleanSettings } from '../../extension/lib/settings.js';

const S = cleanSettings({});
const payload = {
  frame_id: 7, size: { w: 1600, h: 900 }, matched: true, alignment: 'Timeframes in step: 5m up, 1h up; all agree.',
  shapes: [
    { layer: 'zones', type: 'rect', x1: 400, y1: 300, x2: 1500, y2: 340, color: 'rgba(248,113,113,.75)', fill: 'rgba(248,113,113,.13)', label: 'R 100-101' },
    { layer: 'trendlines', type: 'seg', x1: 100, y1: 800, x2: 1500, y2: 200, color: '#f59e0b', dash: [], label: 'Rising trendline 101' },
    { layer: 'htf', type: 'poly', points: [{ x: 0, y: 0 }, { x: 800, y: 450 }], color: '#e5e7eb', dash: [8, 4], label: '1h line' },
    { layer: 'nonsense', type: 'seg', x1: 0, y1: 0, x2: 1, y2: 1, color: '#fff' },
    { layer: 'levels', type: 'seg', x1: 0, y1: 10, x2: 10, y2: 10, color: 'url(javascript:alert(1))' },
  ],
};

test('picture pixels become page pixels of the chart area', () => {
  // A 1600x900 picture of a chart area shown at 800x450 CSS pixels (a screen at 2x).
  const o = toPage(payload, { x: 30, y: 60, w: 800, h: 450 });
  assert.equal(o.shapes.length, 4);                                  // unknown layers are dropped
  const [zone, line, htf, level] = o.shapes;
  assert.deepEqual([zone.x, zone.y, zone.w, zone.h], [200, 150, 550, 20]);
  assert.deepEqual([line.x1, line.y1, line.x2, line.y2], [50, 400, 750, 100]);
  assert.deepEqual(htf.points.map(p => [p.x, p.y]), [[0, 0], [400, 225]]);
  assert.equal(level.color, '#e5e7eb');                               // anything but a plain colour is replaced
  assert.deepEqual(o.counts, { zones: 1, trendlines: 1, htf: 1, levels: 1 });
  assert.equal(o.frameId, 7);
  assert.equal(o.alignment, payload.alignment);
  assert.equal(toPage(payload, null), null);
  assert.equal(toPage({ ...payload, size: { w: 0, h: 0 } }, { x: 0, y: 0, w: 800, h: 450 }), null);
  assert.ok(LAYERS.includes('htf'));
  assert.ok(LAYERS.includes('signals'));                             // Phase 10: traps and trend changes
});

test('drawings are shown only while the screen matches their picture', () => {
  const a = new Uint8Array(THUMB_W * THUMB_H).fill(100);
  const tick = a.slice(); tick.fill(200, 0, 20);                     // the last candle ticks: a tiny change
  const moved = a.slice(); moved.fill(200, 0, Math.round(a.length * 0.2));   // scrolled or a new candle: a big change
  assert.equal(fresh(a, a, S).fresh, true);
  assert.equal(fresh(a, tick, S).fresh, true);
  assert.equal(fresh(a, moved, S).fresh, false);
  assert.match(fresh(a, moved, S).why, /moved/);
  assert.equal(fresh(null, a, S).fresh, false);                      // no picture to compare with: not shown
});

test('only the last few pictures are remembered', () => {
  let m = {};
  for (let id = 1; id <= 6; id++) m = remember(m, id, `t${id}`, 4);
  assert.deepEqual(Object.keys(m), ['3', '4', '5', '6']);
});

test('the verdict and the option writers reach the bar, and only known words do', () => {
  const r = { x: 0, y: 0, w: 800, h: 450 };
  const o = toPage({ ...payload, verdict: { call: 'NO TRADE' }, writers: { symbol: 'NIFTY', buildup: 'CALL BUILDUP HEAVY', side: 'BEARISH' } }, r);
  assert.deepEqual(o.verdict, { call: 'NO TRADE' });
  assert.deepEqual(o.writers, { buildup: 'CALL BUILDUP HEAVY', side: 'BEARISH' });
  for (const call of ['STRONG BUY', 'STRONG SELL']) assert.equal(toPage({ ...payload, verdict: { call } }, r).verdict.call, call);
  assert.equal(toPage({ ...payload, verdict: { call: 'BUY NOW' }, writers: { buildup: 'x' } }, r).verdict, null);
  assert.equal(toPage(payload, r).writers, null);
});

test('the Trendlines button gets its direction and its own layer', () => {
  const payload = { frame_id: 1, size: { w: 100, h: 50 }, trend: { word: 'UP', strong: true, lines: ['Support 10', 'x'.repeat(400)] },
    shapes: [{ layer: 'tl', type: 'seg', x1: 0, y1: 0, x2: 100, y2: 50, color: '#22c55e', label: 'Main uptrend line 10' }] };
  const o = toPage(payload, { x: 0, y: 0, w: 200, h: 100 });
  assert.deepEqual([o.counts.tl, o.trend.word, o.trend.strong, o.trend.lines[1].length], [1, 'UP', true, 240]);
  assert.equal(toPage({ ...payload, trend: { word: '<b>BUY</b>' } }, { x: 0, y: 0, w: 200, h: 100 }).trend, null);
});
