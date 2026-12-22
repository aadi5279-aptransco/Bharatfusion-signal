// node --test tests/js   (the extension's change check and settings, without a browser)
import test from 'node:test';
import assert from 'node:assert/strict';
import { changedPct, classify, decide, toBase64, fromBase64, grayFromRGBA, THUMB_W, THUMB_H } from '../../extension/lib/frame_diff.js';
import { cleanSettings, DEFAULTS } from '../../extension/lib/settings.js';

const S = cleanSettings({});

test('grey copy weights green most, like the eye', () => {
  const g = grayFromRGBA(new Uint8Array([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255, 255, 255, 255, 255]));
  assert.deepEqual([...g], [76, 149, 28, 255]);
});

test('change share', () => {
  const a = new Uint8Array(THUMB_W * THUMB_H).fill(100);
  const b = a.slice();
  assert.equal(changedPct(a, b), 0);
  b.fill(200, 0, 52); // about one percent of the cells
  assert.equal(changedPct(a, b), 1);
  b.fill(110, 52, 104); // a 10-level wobble is not a change
  assert.equal(changedPct(a, b), 1);
  assert.equal(changedPct(null, b), null);
  assert.equal(changedPct(a, new Uint8Array(3)), null);
});

test('small, big, none, first', () => {
  assert.equal(classify(null, S), 'first');
  assert.equal(classify(0, S), 'none');
  assert.equal(classify(0.5, S), 'minor');
  assert.equal(classify(10, S), 'major');
});

test('what gets sent', () => {
  const now = 1_000_000;
  const base = { reason: 'timer', level: 'none', metaChanged: false, lastSentAt: now - 1000, now, s: S };
  assert.deepEqual(decide({ ...base, lastSentAt: null }), { send: true, why: 'first picture' });
  assert.equal(decide({ ...base, reason: 'manual' }).why, 'asked by hand');
  assert.equal(decide({ ...base, metaChanged: true }).why, 'new instrument, timeframe or chart area');
  assert.equal(decide({ ...base, level: 'major' }).why, 'big change');
  assert.equal(decide({ ...base, level: 'minor' }).send, false); // sent a second ago
  assert.equal(decide({ ...base, level: 'minor', lastSentAt: now - 16000 }).why, 'small change');
  assert.equal(decide(base).send, false);
  assert.equal(decide({ ...base, lastSentAt: now - 61000 }).why, 'regular picture');
});

test('base64 round trip', () => {
  const u8 = new Uint8Array(70000).map((_, i) => i % 251);
  assert.deepEqual(fromBase64(toBase64(u8)), u8);
});

test('settings stay on this PC and inside limits', () => {
  assert.equal(cleanSettings({ serverUrl: 'https://evil.example' }).serverUrl, DEFAULTS.serverUrl);
  assert.equal(cleanSettings({ serverUrl: 'http://127.0.0.1:9000/' }).serverUrl, 'http://127.0.0.1:9000');
  assert.equal(cleanSettings({ serverUrl: 'http://localhost.evil.com' }).serverUrl, DEFAULTS.serverUrl);
  assert.equal(cleanSettings({ captureSec: 0.1 }).captureSec, 3);
  assert.equal(cleanSettings({ captureSec: 'x' }).captureSec, DEFAULTS.captureSec);
  const s = cleanSettings({ minorPct: 4, majorPct: 2 });
  assert.ok(s.majorPct > s.minorPct);
  assert.equal(DEFAULTS.serverUrl, 'http://127.0.0.1:8777');
});
