// Visual change check: a small grey copy of the chart is compared with the previous one.
// A candle ticking changes a few cells (small change); a new candle that shifts the chart, a zoom or a new
// instrument changes many (big change). Pure functions, tested with node --test.

export const THUMB_W = 96;
export const THUMB_H = 54;

// Grey copy of an OffscreenCanvas or ImageBitmap (browser only).
export function grayThumb(source) {
  const canvas = new OffscreenCanvas(THUMB_W, THUMB_H);
  const g = canvas.getContext('2d', { willReadFrequently: true });
  g.imageSmoothingEnabled = true;
  g.imageSmoothingQuality = 'medium';
  g.drawImage(source, 0, 0, THUMB_W, THUMB_H);
  return grayFromRGBA(g.getImageData(0, 0, THUMB_W, THUMB_H).data);
}

export function grayFromRGBA(rgba) {
  const out = new Uint8Array(rgba.length / 4);
  for (let i = 0; i < out.length; i++) {
    out[i] = (rgba[4 * i] * 77 + rgba[4 * i + 1] * 150 + rgba[4 * i + 2] * 29) >> 8;
  }
  return out;
}

// Percent of cells whose grey level moved by more than `delta`. null when there is nothing to compare with.
export function changedPct(prev, next, delta = 14) {
  if (!prev || !next || prev.length !== next.length || !prev.length) return null;
  let changed = 0;
  for (let i = 0; i < prev.length; i++) if (Math.abs(prev[i] - next[i]) > delta) changed++;
  return Math.round((changed * 10000) / prev.length) / 100;
}

export function classify(pct, s) {
  if (pct === null || pct === undefined) return 'first';
  if (pct >= s.majorPct) return 'major';
  if (pct >= s.minorPct) return 'minor';
  return 'none';
}

// Whether this look at the chart is sent to the engine, and why.
export function decide({ reason, level, metaChanged, lastSentAt, now, s }) {
  const since = lastSentAt ? now - lastSentAt : Infinity;
  if (reason === 'manual') return { send: true, why: 'asked by hand' };
  if (!lastSentAt) return { send: true, why: 'first picture' };
  if (metaChanged) return { send: true, why: 'new instrument, timeframe or chart area' };
  if (level === 'major') return { send: true, why: 'big change' };
  if (level === 'minor' && since >= s.prelimSec * 1000) return { send: true, why: 'small change' };
  if (since >= s.fullSec * 1000) return { send: true, why: 'regular picture' };
  return { send: false, why: level === 'none' ? 'no change' : 'small change, sent a moment ago' };
}

export function toBase64(u8) {
  let s = '';
  for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  return btoa(s);
}

export function fromBase64(text) {
  const s = atob(text);
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}
