// Shared helpers for the content script, service worker and popup.
// Loaded as a classic script; exposes globalThis.FYTD (and module.exports for tests).
(function (root) {
  'use strict';

  const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
  const YT_HOST_RE = /(^|\.)(youtube\.com|youtube-nocookie\.com)$/;
  const PATH_ID_RE = /^\/(shorts|embed|live|v)\/([^/?#]+)/;

  const DEFAULT_SETTINGS = Object.freeze({
    folder: '',
    defaultQuality: '1080',
    filenameTemplate: '{title} [{id}]',
    showThumbButtons: true,
  });

  const QUALITY_CHOICES = Object.freeze([
    ['best', 'Best available'], ['2160', '2160p (4K)'], ['1440', '1440p'], ['1080', '1080p'],
    ['720', '720p'], ['480', '480p'], ['360', '360p'], ['mp3', 'MP3 audio'], ['m4a', 'M4A audio'],
  ]);

  const ACTIVE_STATUSES = Object.freeze(['starting', 'listing', 'downloading', 'saving', 'processing']);
  const YT_CHANNEL_PATH_RE = /^\/(@[^/]+|channel\/[^/]+|c\/[^/]+|user\/[^/]+)/;
  const TIKTOK_PROFILE_PATH_RE = /^\/(@[^/]+)\/?$/;
  const MAX_URL_LENGTH = 2000;
  const IG_POST_PATH_RE = /^\/(?:[^/]+\/)?(p|reels?|tv)\/([\w-]+)/;
  const IG_PROFILE_PATH_RE = /^\/([\w.]{1,30})\/?(?:(?:posts|reels|tagged)\/?)?$/;
  const IG_NOT_PROFILES = new Set(['p', 'reel', 'reels', 'tv', 'stories', 'explore', 'accounts', 'direct', 'about',
    'legal', 'developer', 'web', 'api', 'challenge', 'emails', 'session', 'privacy', 'terms', 'oauth', 'share']);

  /** An http(s) URL object for any link ("tiktok.com/@x" gets https://), or null. */
  function toUrl(input, base) {
    if (typeof input !== 'string') return null;
    let text = input.trim();
    if (!text) return null;
    if (!base && !/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = 'https://' + text;
    try {
      const url = new URL(text, base);
      return url.protocol === 'https:' || url.protocol === 'http:' ? url : null;
    } catch {
      return null;
    }
  }

  /** Any http(s) link, normalized (for TikTok, X, Vimeo, channels, playlists…). Null if invalid. */
  function parseUrl(input) {
    const url = toUrl(input);
    return url && url.hostname.includes('.') && url.href.length <= MAX_URL_LENGTH ? url.href : null;
  }

  /** Whole-channel link for a YouTube channel page or a TikTok profile, else null. */
  function channelUrl(input) {
    const url = toUrl(input);
    if (!url) return null;
    const host = url.hostname.toLowerCase();
    const yt = YT_HOST_RE.test(host) && url.pathname.match(YT_CHANNEL_PATH_RE);
    if (yt) return `https://www.youtube.com/${yt[1]}`; // channel root: Videos, Shorts and Live
    const tiktok = /(^|\.)tiktok\.com$/.test(host) && url.pathname.match(TIKTOK_PROFILE_PATH_RE);
    return tiktok ? `https://www.tiktok.com/${tiktok[1]}` : null;
  }

  /** Instagram profile (https://www.instagram.com/nasa/) or post/reel link, normalized; else null. */
  function instagramUrl(input) {
    const url = toUrl(input);
    if (!url || !/(^|\.)instagram\.com$/i.test(url.hostname)) return null;
    const post = url.pathname.match(IG_POST_PATH_RE);
    if (post) return `https://www.instagram.com/${post[1] === 'reels' ? 'reel' : post[1]}/${post[2]}/`;
    const user = url.pathname.match(IG_PROFILE_PATH_RE);
    return user && !IG_NOT_PROFILES.has(user[1].toLowerCase()) ? `https://www.instagram.com/${user[1]}/` : null;
  }

  /** Extract an 11-char video ID from any YouTube link (or a bare ID). Returns null if invalid. */
  function parseVideoId(input, base) {
    if (typeof input !== 'string') return null;
    if (VIDEO_ID_RE.test(input.trim())) return input.trim();
    const url = toUrl(input, base);
    if (!url) return null;
    const host = url.hostname.toLowerCase();
    let id = null;
    if (host === 'youtu.be' || host === 'www.youtu.be') {
      id = url.pathname.split('/')[1];
    } else if (YT_HOST_RE.test(host)) {
      if (url.pathname === '/watch') id = url.searchParams.get('v');
      else {
        const match = url.pathname.match(PATH_ID_RE);
        id = match && match[2];
      }
    }
    return id && VIDEO_ID_RE.test(id) ? id : null;
  }

  function isVideoId(value) {
    return typeof value === 'string' && VIDEO_ID_RE.test(value);
  }

  /** 48234567 -> "48.2 MB"; approximate -> "~48 MB". */
  function formatBytes(bytes, approx) {
    if (typeof bytes !== 'number' || !isFinite(bytes) || bytes <= 0) return 'size unknown';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let value = bytes;
    let unit = 0;
    while (value >= 1000 && unit < units.length - 1) {
      value /= 1000;
      unit += 1;
    }
    const digits = unit === 0 ? 0 : approx ? (value < 10 ? 1 : 0) : 1;
    return (approx ? '~' : '') + value.toFixed(digits) + ' ' + units[unit];
  }

  function formatSpeed(bytesPerSec) {
    return typeof bytesPerSec === 'number' && bytesPerSec > 0 ? formatBytes(bytesPerSec, false) + '/s' : '';
  }

  /** 65 -> "1:05", 3723 -> "1:02:03". */
  function formatDuration(seconds) {
    if (typeof seconds !== 'number' || !isFinite(seconds) || seconds < 0) return '';
    const total = Math.round(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = String(total % 60).padStart(2, '0');
    return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
  }

  /** Human label for an option, e.g. "1080p60 · MP4" or "MP3 · 192 kbps". */
  function optionTitle(option) {
    if (option.kind === 'audio') return option.label + (option.bitrate ? ` · ${option.bitrate} kbps` : '');
    return `${option.label} · ${option.ext.toUpperCase()}`;
  }

  /** The option matching the user's default-quality setting, or null. */
  function pickDefault(options, pref) {
    if (!Array.isArray(options) || !options.length) return null;
    if (pref === 'mp3' || pref === 'm4a') return options.find((o) => o.ext === pref) || null;
    const videos = options.filter((o) => o.kind === 'video');
    const mp4First = (list) => list.find((o) => o.ext === 'mp4') || list[0] || null;
    if (pref === 'best' || !pref) return mp4First(videos.filter((o) => o.height === (videos[0] || {}).height));
    const limit = Number(pref);
    const fitting = videos.filter((o) => o.height <= limit);
    if (!fitting.length) return mp4First(videos.slice(-1));
    return mp4First(fitting.filter((o) => o.height === fitting[0].height));
  }

  /** "1080" -> "1080p", "mp3" -> "MP3 audio" (the default-quality setting's own label). */
  function qualityName(value) {
    const choice = QUALITY_CHOICES.find(([key]) => key === value);
    return choice ? choice[1] : String(value || '');
  }

  function statusText(job) {
    switch (job.status) {
      case 'starting': return 'Starting…';
      case 'listing': return `Finding videos… ${job.count || 0} found`;
      case 'saving': return `${job.saved || 0} files saved…`;
      case 'downloading': {
        const bits = [`${(job.percent || 0).toFixed(0)}%`];
        if (job.count) bits.unshift(`Video ${job.item || 1} of ${job.count}`);
        if (job.speed) bits.push(formatSpeed(job.speed));
        if (typeof job.eta === 'number') bits.push(formatDuration(job.eta) + ' left');
        return bits.join(' · ');
      }
      case 'processing': return job.stage === 'ExtractAudio' ? 'Converting to MP3…' : 'Merging video and audio…';
      case 'done':
        if (job.kind !== 'channel') return 'Saved';
        return (job.count ? `Saved ${job.saved || 0} of ${job.count} videos` : `Saved ${job.saved || 0} files`)
          + (job.partial ? ' · the site stopped listing early, run it again for the rest' : '');
      case 'cancelled': return 'Cancelled';
      case 'interrupted': return 'Interrupted (browser was closed)';
      default: return job.error || 'Failed';
    }
  }

  function isActive(job) {
    return ACTIVE_STATUSES.includes(job.status);
  }

  /** Tiny DOM builder: el('div', {class: 'x', onclick: fn}, 'text', child). Text is never parsed as HTML. */
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
      else if (key === 'text') node.textContent = value;
      else node.setAttribute(key, value === true ? '' : String(value));
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(child instanceof Node ? child : String(child));
    }
    return node;
  }

  const api = Object.freeze({
    DEFAULT_SETTINGS, QUALITY_CHOICES, parseVideoId, parseUrl, channelUrl, instagramUrl, isVideoId, formatBytes, formatSpeed,
    formatDuration, optionTitle, pickDefault, qualityName, statusText, isActive, el,
  });

  root.FYTD = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(globalThis);
