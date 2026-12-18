// Settings shared by the background worker, the popup and the options page.
export const DEFAULTS = Object.freeze({
  serverUrl: 'http://127.0.0.1:8777', // The engine on this PC. Only 127.0.0.1 or localhost is accepted.
  captureSec: 5,     // Look at the chart this often and check what changed.
  prelimSec: 15,     // Send a small change (a candle ticking) at most this often.
  fullSec: 60,       // Send a picture at least this often while monitoring, even when nothing moved.
  minorPct: 0.2,     // Share of the small grey copy that must change to count as a small change.
  majorPct: 6,       // ... and as a big change (new candle shifts the chart, zoom, new instrument).
  showOutline: true, // Thin dashed outline around the chart being watched (hidden at the moment of each capture).
  showDrawings: true, // Levels, zones, lines and patterns drawn over the chart (hidden at the moment of each capture).
});

const LIMITS = { captureSec: [3, 60], prelimSec: [5, 300], fullSec: [15, 900], minorPct: [0.05, 5], majorPct: [1, 50] };
const LOCAL = /^http:\/\/(127\.0\.0\.1|localhost)(:\d{2,5})?$/;

export function cleanSettings(raw) {
  const s = { ...DEFAULTS, ...(raw && typeof raw === 'object' ? raw : {}) };
  for (const [key, [lo, hi]] of Object.entries(LIMITS)) {
    const n = Number(s[key]);
    s[key] = Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : DEFAULTS[key];
  }
  s.serverUrl = typeof s.serverUrl === 'string' && LOCAL.test(s.serverUrl.trim().replace(/\/+$/, ''))
    ? s.serverUrl.trim().replace(/\/+$/, '') : DEFAULTS.serverUrl;
  if (s.majorPct <= s.minorPct) s.majorPct = Math.min(LIMITS.majorPct[1], s.minorPct * 10);
  if (s.prelimSec < s.captureSec) s.prelimSec = s.captureSec;
  if (s.fullSec < s.prelimSec) s.fullSec = s.prelimSec;
  s.showOutline = s.showOutline !== false;
  s.showDrawings = s.showDrawings !== false;
  return s;
}

export async function loadSettings() {
  const { settings } = await chrome.storage.local.get('settings');
  return cleanSettings(settings);
}

export async function saveSettings(partial) {
  const next = cleanSettings({ ...(await loadSettings()), ...partial });
  await chrome.storage.local.set({ settings: next });
  return next;
}
