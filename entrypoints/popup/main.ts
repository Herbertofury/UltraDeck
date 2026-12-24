import { browser } from 'wxt/browser';
import './style.css';

type DeckState = { version?: string; site?: string; siteLabel?: string; diagnostics?: Record<string, any>; settings?: Record<string, any> };
type SiteId = 'tumblr' | 'patreon' | 'x' | 'tiktok';
type SiteSettings = Record<SiteId, boolean>;
const SITE_KEY = 'ultradeckSites';
const SURROUND_KEY = 'ultradeckSurroundSites';
const SITE_DEFAULTS: SiteSettings = Object.freeze({ tumblr:true, patreon:true, x:true, tiktok:true });
const SURROUND_DEFAULTS: SiteSettings = Object.freeze({ tumblr:false, patreon:false, x:false, tiktok:false });
const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const status = $('status'), hint = $('hint'), diag = $('diag');
const columns = $<HTMLSelectElement>('columns');
for (let i = 1; i <= 20; i += 1) columns.append(new Option(String(i), String(i)));
let state: DeckState | null = null;
let sites: SiteSettings = { ...SITE_DEFAULTS };
let savedSites: SiteSettings = { ...SITE_DEFAULTS };
const pendingSiteEdits: Partial<SiteSettings> = {};
const siteEditVersions: Partial<Record<SiteId, number>> = {};
let siteSaveQueue = Promise.resolve();
let siteRevision = 0;
let surroundSites: SiteSettings = { ...SURROUND_DEFAULTS };
let surroundSaveQueue = Promise.resolve();
let surroundEditVersion = 0;
let pendingSurroundEdit: boolean | null = null;
let activeSite: SiteId | null = null;
let timer = 0;
let pendingSliderSettings: Record<string, number> = {};

function siteForUrl(url?: string): SiteId | null {
  if (!url) return null;
  try {
    const host = new URL(url).hostname.toLowerCase().replace(/^www\./, '');
    if (host === 'tumblr.com') return 'tumblr';
    if (host === 'patreon.com') return 'patreon';
    if (host === 'x.com' || host === 'twitter.com') return 'x';
    if (host === 'tiktok.com' || host.endsWith('.tiktok.com')) return 'tiktok';
  } catch {}
  return null;
}
function normalizeMap(value: unknown, defaults: SiteSettings): SiteSettings {
  const out: SiteSettings = { ...defaults };
  if (value && typeof value === 'object') for (const id of Object.keys(defaults) as SiteId[]) {
    const next = (value as Partial<SiteSettings>)[id];
    if (typeof next === 'boolean') out[id] = next;
  }
  return out;
}
function setDeckControlsEnabled(enabled: boolean) {
  document.querySelectorAll<HTMLElement>('.deck-controls').forEach((section) => {
    section.classList.toggle('disabled', !enabled);
    section.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLButtonElement>('input,select,button').forEach((control) => { control.disabled = !enabled; });
  });
  $<HTMLInputElement>('surround').disabled = !enabled || !activeSite;
}
function renderSiteEnablement() {
  for (const id of Object.keys(SITE_DEFAULTS) as SiteId[]) $<HTMLInputElement>(`site-${id}`).checked = sites[id];
}
function renderSiteToggles() {
  renderSiteEnablement();
  $<HTMLInputElement>('surround').checked = Boolean(pendingSurroundEdit ?? (activeSite && surroundSites[activeSite]));
}
async function activeTab() {
  const tabs = await browser.tabs.query({ active:true, currentWindow:true });
  return tabs[0];
}
async function command(type: string, value?: unknown) {
  if (activeSite && !sites[activeSite]) throw new Error(`UltraDeck is disabled on ${activeSite}.`);
  const tab = await activeTab();
  if (!tab?.id) throw new Error('No active tab');
  const response = await browser.tabs.sendMessage(tab.id, { type, value }) as { ok:boolean; disabled?:boolean; site?:string; payload?:DeckState; error?:string };
  if (!response?.ok) throw new Error(response?.error || 'UltraDeck bridge unavailable');
  if (activeSite && !sites[activeSite]) { renderDisabled(activeSite); return null; }
  state = response.payload || null;
  render();
  return state;
}
function render() {
  const d = state?.diagnostics || {}, s = state?.settings || {};
  $('version').textContent = state?.version ? `v${state.version}` : 'v8.5.0';
  $('posts').textContent = String(d.cachedPosts ?? d.posts ?? 0);
  $('cols').textContent = String(d.renderedColumns ?? d.columns ?? 0);
  $('media').textContent = String(d.mediaQualityReady ?? d.media?.qualityReady ?? 0);
  columns.value = String(s.columns ?? 'auto');
  $<HTMLSelectElement>('layout').value = String(s.layoutMode ?? 'masonry');
  $<HTMLInputElement>('mediaOnly').checked = Boolean(s.mediaOnly ?? false);
  $<HTMLInputElement>('turbo').checked = Boolean(s.turboMedia ?? true);
  $<HTMLInputElement>('surround').checked = Boolean(pendingSurroundEdit ?? s.surroundMode ?? (activeSite ? surroundSites[activeSite] : false));
  $<HTMLInputElement>('minWidth').value = String(s.minCardWidth ?? 320);
  $('minWidthOut').textContent = `${s.minCardWidth ?? 320}px`;
  $<HTMLInputElement>('minHeight').value = String(s.minCardHeight ?? 0);
  $('minHeightOut').textContent = Number(s.minCardHeight ?? 0) ? `${s.minCardHeight}px` : 'Natural';
  $<HTMLInputElement>('gap').value = String(s.gap ?? 16);
  $('gapOut').textContent = `${s.gap ?? 16}px`;
  diag.textContent = JSON.stringify(d, null, 2);
  const label = String(state?.siteLabel || d.siteLabel || state?.site || d.site || activeSite || 'site');
  status.textContent = `Live · ${label}`;
  status.classList.add('ok');
  status.classList.remove('disabled-status');
  hint.textContent = `Settings are synchronized with ${label} and extension storage.`;
  setDeckControlsEnabled(true);
}
function renderDisabled(site: SiteId) {
  state = null;
  $('posts').textContent = '0'; $('cols').textContent = '0'; $('media').textContent = '0'; diag.textContent = '{}';
  const siteLabel: Record<SiteId,string> = { tumblr:'Tumblr', patreon:'Patreon', x:'X', tiktok:'TikTok' };
  status.textContent = `Disabled · ${siteLabel[site]}`;
  status.classList.remove('ok'); status.classList.add('disabled-status');
  hint.textContent = 'Enable this site above to reload the active tab with UltraDeck.';
  setDeckControlsEnabled(false);
}
function showSiteTransition(site: SiteId) {
  if (sites[site]) {
    status.textContent = 'Reloading';
    hint.textContent = 'UltraDeck is enabling on this tab…';
    setDeckControlsEnabled(false);
  } else renderDisabled(site);
}
function fail(error: unknown) {
  status.textContent = activeSite ? 'Not connected' : 'Unsupported tab';
  status.classList.remove('ok', 'disabled-status');
  hint.textContent = error instanceof Error ? error.message : String(error);
  setDeckControlsEnabled(Boolean(activeSite && sites[activeSite]));
}
function bind(id: string, type: string, value?: () => unknown) { $(id).addEventListener('click', () => void command(type, value?.()).catch(fail)); }

columns.addEventListener('change', () => void command('setColumns', columns.value === 'auto' ? 'auto' : Number(columns.value)).catch(fail));
$<HTMLSelectElement>('layout').addEventListener('change', (e) => void command('setSettings', { layoutMode:(e.currentTarget as HTMLSelectElement).value }).catch(fail));
$<HTMLInputElement>('mediaOnly').addEventListener('change', (e) => void command('setSettings', { mediaOnly:(e.currentTarget as HTMLInputElement).checked }).catch(fail));
$<HTMLInputElement>('turbo').addEventListener('change', (e) => void command('setSettings', { turboMedia:(e.currentTarget as HTMLInputElement).checked }).catch(fail));
$<HTMLInputElement>('surround').addEventListener('change', (event) => {
  if (!activeSite) return;
  const site = activeSite;
  const checked = (event.currentTarget as HTMLInputElement).checked;
  const version = ++surroundEditVersion;
  pendingSurroundEdit = checked;
  // Keep persistence and the live command ordered together. An older response
  // must not redraw over a newer checkbox edit waiting in this queue.
  surroundSaveQueue = surroundSaveQueue.then(async () => {
    const next = { ...surroundSites, [site]:checked };
    try {
      await browser.storage.local.set({ [SURROUND_KEY]:next });
      surroundSites = next;
    } catch (error) {
      if (surroundEditVersion === version) pendingSurroundEdit = null;
      $<HTMLInputElement>('surround').checked = pendingSurroundEdit ?? surroundSites[site];
      fail(error);
      return;
    }
    if (surroundEditVersion === version) pendingSurroundEdit = null;
    await command('setSettings', { surroundMode:checked }).catch(fail);
  });
  return surroundSaveQueue;
});
for (const id of ['minWidth','minHeight','gap']) $<HTMLInputElement>(id).addEventListener('input', () => {
  if (timer) clearTimeout(timer);
  const input = $<HTMLInputElement>(id);
  $(id+'Out').textContent = id === 'minHeight' && Number(input.value) === 0 ? 'Natural' : `${input.value}px`;
  const payload = id === 'minWidth' ? { minCardWidth:Number(input.value) } : id === 'minHeight' ? { minCardHeight:Number(input.value) } : { gap:Number(input.value) };
  Object.assign(pendingSliderSettings, payload);
  timer = window.setTimeout(() => {
    const settings = pendingSliderSettings;
    pendingSliderSettings = {};
    timer = 0;
    void command('setSettings', settings).catch(fail);
  }, 100);
});
for (const id of Object.keys(SITE_DEFAULTS) as SiteId[]) $<HTMLInputElement>(`site-${id}`).addEventListener('change', (event) => {
  const checked = (event.currentTarget as HTMLInputElement).checked;
  const version = siteEditVersions[id] = (siteEditVersions[id] || 0) + 1;
  pendingSiteEdits[id] = checked;
  // Persist each edit against the last successful write, not an optimistic
  // snapshot containing unrelated edits which may still fail.
  siteSaveQueue = siteSaveQueue.then(async () => {
    try {
      await hydration;
      const readRevision = siteRevision;
      const current = await browser.storage.local.get(SITE_KEY);
      if (siteRevision === readRevision) savedSites = normalizeMap(current[SITE_KEY], SITE_DEFAULTS);
      const next = { ...savedSites, [id]:checked };
      const writeRevision = siteRevision;
      await browser.storage.local.set({ [SITE_KEY]:next });
      if (siteRevision === writeRevision) savedSites = next;
      if (siteEditVersions[id] === version) delete pendingSiteEdits[id];
      sites = { ...savedSites, ...pendingSiteEdits };
      renderSiteToggles();
      if (activeSite === id && siteEditVersions[id] === version) showSiteTransition(id);
    } catch (error) {
      if (siteEditVersions[id] === version) delete pendingSiteEdits[id];
      sites = { ...savedSites, ...pendingSiteEdits };
      renderSiteToggles();
      fail(error);
    }
  });
  return siteSaveQueue;
});
$('openOptions').addEventListener('click', () => void browser.runtime.openOptionsPage());
bind('nav','toggleNav'); bind('extras','toggleExtras'); bind('focus','toggleFocus'); bind('sync','syncMedia'); bind('rebalance','rebalance'); bind('rescan','rescan');

browser.storage.onChanged?.addListener((changes, area) => {
  if (area !== 'local' || !changes[SITE_KEY]) return;
  const before = activeSite ? sites[activeSite] : null;
  siteRevision += 1;
  savedSites = normalizeMap(changes[SITE_KEY].newValue, SITE_DEFAULTS);
  sites = { ...savedSites, ...pendingSiteEdits };
  renderSiteEnablement();
  if (activeSite && pendingSiteEdits[activeSite] === undefined && before !== sites[activeSite]) showSiteTransition(activeSite);
});

async function hydrate() {
  const readRevision = siteRevision;
  const [siteStored, surroundStored, tab] = await Promise.all([
    browser.storage.local.get(SITE_KEY),
    browser.storage.local.get(SURROUND_KEY),
    activeTab(),
  ]);
  if (siteRevision === readRevision) savedSites = normalizeMap(siteStored[SITE_KEY], SITE_DEFAULTS);
  sites = { ...savedSites, ...pendingSiteEdits };
  surroundSites = normalizeMap(surroundStored[SURROUND_KEY], SURROUND_DEFAULTS);
  activeSite = siteForUrl(tab?.url);
  renderSiteToggles();
}
const hydration = hydrate();
async function init() {
  await hydration;
  if (!activeSite) { fail(new Error('Open Tumblr, Patreon, X, or TikTok in the active tab.')); return; }
  if (!sites[activeSite]) { renderDisabled(activeSite); return; }
  await command('getState');
}
void init().catch(fail);
