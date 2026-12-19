import { loadSettings, saveSettings } from './lib/settings.js';

const $ = id => document.getElementById(id);
const FIELDS = ['serverUrl', 'captureSec', 'prelimSec', 'fullSec', 'minorPct', 'majorPct'];
const ALL = { origins: ['<all_urls>'] };

async function fill() {
  $('version').textContent = `version ${chrome.runtime.getManifest().version}`;
  const s = await loadSettings();
  for (const k of FIELDS) $(k).value = s[k];
  $('showOutline').checked = s.showOutline;
  $('showDrawings').checked = s.showDrawings;
  const has = await chrome.permissions.contains(ALL);
  $('permState').textContent = has ? 'Allowed: monitoring keeps working after reloads.' : 'Not allowed: press the extension icon once on a tab before monitoring it.';
  $('grant').classList.toggle('hidden', has);
  $('revoke').classList.toggle('hidden', !has);
  const { regions = {} } = await chrome.storage.local.get('regions');
  const body = $('regions');
  body.replaceChildren();
  for (const [host, r] of Object.entries(regions)) {
    const tr = document.createElement('tr');
    const a = document.createElement('td'); a.textContent = host;
    const b = document.createElement('td'); b.textContent = `${Math.round(r.fw * 100)}% × ${Math.round(r.fh * 100)}% of the window`;
    const c = document.createElement('td');
    const del = document.createElement('button'); del.textContent = 'Forget';
    del.addEventListener('click', async () => { delete regions[host]; await chrome.storage.local.set({ regions }); fill(); });
    c.append(del); tr.append(a, b, c); body.append(tr);
  }
}

$('save').addEventListener('click', async () => {
  const partial = Object.fromEntries(FIELDS.map(k => [k, k === 'serverUrl' ? $(k).value : Number($(k).value)]));
  partial.showOutline = $('showOutline').checked;
  partial.showDrawings = $('showDrawings').checked;
  const s = await saveSettings(partial);
  $('saved').textContent = s.serverUrl !== partial.serverUrl.trim().replace(/\/+$/, '')
    ? 'Saved. The engine address must be on this PC, so the default was kept.' : 'Saved. Monitoring picks this up at its next start.';
  fill();
});
$('grant').addEventListener('click', async () => { await chrome.permissions.request(ALL); fill(); });
$('revoke').addEventListener('click', async () => { await chrome.permissions.remove(ALL); fill(); });
fill();
