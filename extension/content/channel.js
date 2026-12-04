// One-click button on YouTube channels, TikTok profiles (every video, default quality) and Instagram
// profiles and posts (every photo and reel, original quality). It floats in a corner: no site selectors.
(() => {
  'use strict';
  if (window.__fytdChannelLoaded) return;
  window.__fytdChannelLoaded = true;

  const { channelUrl, instagramUrl, qualityName, DEFAULT_SETTINGS } = window.FYTD;

  // ponytail: polls the URL once a second; all three sites are SPAs and only YouTube fires a navigation event.
  const CHECK_MS = 1000;
  const FEEDBACK_MS = 5000;
  const ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 20h14v-2H5v2zM19 9h-4V3H9v6H5l7 7 7-7z"/></svg>';
  const CSS = `
    :host { position: fixed; right: 24px; bottom: 24px; z-index: 2147483645; }
    :host([hidden]) { display: none; }
    :host([data-site="instagram"]) { bottom: 96px; } /* clear of Instagram's "Messages" pill */
    button { display: inline-flex; align-items: center; gap: 8px; height: 44px; max-width: 360px; padding: 0 18px 0 14px;
      border: 0; border-radius: 22px; cursor: pointer; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
      font: 600 14px/44px "Roboto", "Arial", sans-serif; color: #fff; background: #e62117;
      box-shadow: 0 4px 16px rgba(0,0,0,.35); transition: background .15s, transform .15s; }
    button:hover { background: #c4140c; transform: translateY(-1px); }
    button:active { background: #a8110a; transform: none; }
    button:disabled { cursor: default; opacity: .85; }
    button:focus-visible { outline: 2px solid #3ea6ff; outline-offset: 2px; }
    svg { width: 22px; height: 22px; fill: currentColor; flex: none; }
    @media (prefers-reduced-motion: reduce) { button { transition: none; } }`;

  let host = null;
  let button = null;
  let label = null;

  function build() {
    host = document.createElement('fytd-channel-btn');
    const root = host.attachShadow({ mode: 'open' });
    root.innerHTML = `<style>${CSS}</style><button type="button">${ICON}<span></span></button>`; // static
    button = root.querySelector('button');
    label = root.querySelector('span');
    button.addEventListener('click', onClick);
    for (const type of ['keydown', 'keyup']) host.addEventListener(type, (e) => e.stopPropagation()); // no site shortcuts
    host.dataset.site = /(^|\.)instagram\.com$/.test(location.hostname) ? 'instagram' : '';
    document.documentElement.appendChild(host);
  }

  function readableName(url) {
    const path = new URL(url).pathname.replace(/\/$/, '').slice(1);
    try {
      return decodeURIComponent(path); // non-Latin handles arrive percent-encoded
    } catch {
      return path; // malformed %-sequence: show it as it is
    }
  }

  /** What the button would download on this page, or null. */
  function pageTarget() {
    const channel = channelUrl(location.href);
    if (channel) return { url: channel, label: 'Download channel', name: readableName(channel), instagram: false };
    const ig = instagramUrl(location.href);
    if (!ig) return null;
    const isPost = /\/(p|reel|tv)\//.test(ig);
    return {
      url: ig, instagram: true,
      label: isPost ? 'Download post' : 'Download profile',
      name: isPost ? 'this Instagram post' : '@' + readableName(ig),
    };
  }

  function sync() {
    const target = pageTarget();
    if (target && !host) build();
    if (!host) return;
    host.hidden = !target;
    if (target && !button.disabled) label.textContent = target.label;
  }

  async function send(message) {
    try {
      return (await chrome.runtime.sendMessage(message)) || { ok: false, error: 'No response from the extension.' };
    } catch {
      return { ok: false, error: 'The extension was updated. Reload this page to continue.' };
    }
  }

  async function defaultQuality() {
    try {
      const { settings } = await chrome.storage.sync.get('settings');
      return qualityName({ ...DEFAULT_SETTINGS, ...(settings || {}) }.defaultQuality);
    } catch {
      return qualityName(DEFAULT_SETTINGS.defaultQuality);
    }
  }

  function flash(text) {
    label.textContent = text;
    button.title = text;
    setTimeout(() => {
      button.title = '';
      button.disabled = false;
      sync();
    }, FEEDBACK_MS);
  }

  async function onClick(event) {
    event.stopPropagation();
    const target = pageTarget();
    if (!target || button.disabled) return;
    // A channel can hold thousands of videos: one confirm guards against a stray click.
    const question = target.instagram
      ? `Download every photo and video from ${target.name} (original quality)?`
      : `Download every video from ${target.name} (${await defaultQuality()})?`;
    if (!window.confirm(`${question}\n\nProgress is shown in the extension's toolbar popup.`)) return;
    button.disabled = true;
    label.textContent = 'Starting…';
    const res = await send({ type: 'downloadChannel', url: target.url, title: target.name });
    flash(res.ok ? 'Started ✓ Progress is in the toolbar popup' : res.error || 'Something went wrong.');
  }

  sync();
  setInterval(sync, CHECK_MS);
})();
