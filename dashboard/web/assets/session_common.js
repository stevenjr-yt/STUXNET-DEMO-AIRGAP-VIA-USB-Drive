(function () {
  'use strict';
  const params = new URLSearchParams(location.search);
  let sid = params.get('sid') || '';
  if (!/^[A-Za-z0-9_.-]{1,64}$/.test(sid)) sid = '';
  const origFetch = window.fetch.bind(window);

  function isApiPath(pathname) {
    return pathname.indexOf('/api/') === 0 && pathname !== '/api/sessions';
  }

  function withSidUrl(url) {
    if (!sid || typeof url !== 'string') return url;
    try {
      const u = new URL(url, location.origin);
      if (u.origin !== location.origin || !isApiPath(u.pathname)) return url;
      if (!u.searchParams.has('sid')) u.searchParams.set('sid', sid);
      return u.pathname + u.search + u.hash;
    } catch (e) {
      return url;
    }
  }

  function withSidOpts(opts) {
    if (!sid || !opts || !opts.body) return opts;
    try {
      const headers = opts.headers || {};
      const ct = String(headers['Content-Type'] || headers['content-type'] || '');
      if (typeof opts.body === 'string' &&
          (ct.indexOf('application/json') !== -1 || opts.body.trim().charAt(0) === '{')) {
        const obj = JSON.parse(opts.body);
        if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
          obj.sid = sid;
          return Object.assign({}, opts, { body: JSON.stringify(obj) });
        }
      }
    } catch (e) {}
    return opts;
  }

  window.fetch = function (input, init) {
    if (typeof input === 'string') {
      return origFetch(withSidUrl(input), withSidOpts(init));
    }
    if (input && typeof input === 'object' && input.url && input.url.indexOf(location.origin) === 0) {
      try {
        const u = new URL(input.url);
        if (isApiPath(u.pathname)) {
          const newUrl = withSidUrl(input.url);
          if (newUrl !== input.url) input = new Request(newUrl, input);
        }
      } catch (e) {}
    }
    return origFetch(input, init);
  };

  function setLinkSid(anchor) {
    const href = anchor.getAttribute('href');
    if (!href || href.charAt(0) !== '/' || href.indexOf('//') === 0) return;
    try {
      const u = new URL(href, location.origin);
      const p = u.pathname;
      if (!(p === '/' || p === '/desktop' || p === '/nas' || p === '/multi' || p === '/keylog' || p === '/camera-log')) return;
      if (sid) u.searchParams.set('sid', sid);
      else u.searchParams.delete('sid');
      anchor.setAttribute('href', u.pathname + (u.search || '') + (u.hash || ''));
    } catch (e) {}
  }

  function updateLinks(root) {
    (root || document).querySelectorAll('a[href]').forEach(setLinkSid);
  }

  function ensureAccountTab() {
    const nav = document.querySelector('.top-nav');
    if (!nav || document.getElementById('tab-account')) return;
    const a = document.createElement('a');
    a.id = 'tab-account';
    a.href = '/account';
    a.className = 'tab-btn tab-inactive';
    a.textContent = '🔐 Akun';
    nav.appendChild(a);
  }

  function ensureLogoutButton() {
    const nav = document.querySelector('.top-nav');
    if (!nav || document.getElementById('btn-logout')) return;
    const a = document.createElement('a');
    a.id = 'btn-logout';
    a.href = '/logout';
    a.className = 'tab-btn tab-inactive';
    a.textContent = '🚪 Logout';
    a.style.cssText = 'background:rgba(239,68,68,.12);color:#fca5a5;border:1px solid rgba(239,68,68,.35);';
    nav.appendChild(a);
  }

  // Auto-logout kalau user idle 1 menit di halaman web. Pengecualian: halaman
  // Remote Desktop (/desktop) yang sedang terbuka & live streaming dianggap
  // aktif menonton walau mouse tidak digerakkan.
  const IDLE_MS = 60000;
  const LIVE_VIEW_PATH = (location.pathname === '/desktop' || location.pathname === '/dekstop');
  let lastActivity = Date.now();
  let loggingOut = false;
  function markActivity() {
    if (!loggingOut) lastActivity = Date.now();
  }
  ['mousemove', 'mousedown', 'pointerdown', 'touchstart', 'keydown', 'click', 'scroll', 'wheel'].forEach(function (ev) {
    window.addEventListener(ev, markActivity, { capture: true, passive: true });
  });
  function isLiveViewing() {
    return LIVE_VIEW_PATH && document.visibilityState === 'visible';
  }
  function doIdleLogout() {
    if (loggingOut) return;
    loggingOut = true;
    try { localStorage.removeItem('stuxnet_sid'); } catch (e) {}
    location.replace('/logout');
  }
  setInterval(function () {
    if (loggingOut) return;
    if (!isLiveViewing() && Date.now() - lastActivity >= IDLE_MS) doIdleLogout();
  }, 1000);
  setInterval(function () {
    if (loggingOut) return;
    if (isLiveViewing() || Date.now() - lastActivity < 55000) {
      origFetch('/api/session?hb=1', { cache: 'no-store' })
        .then(function (r) { if (r.status === 401) doIdleLogout(); })
        .catch(function () {});
    }
  }, 10000);

  function ensureMultiTab() {
    const nav = document.querySelector('.top-nav');
    if (!nav) return null;
    let tab = document.getElementById('tab-multi');
    if (!tab) {
      tab = document.createElement('a');
      tab.id = 'tab-multi';
      tab.href = '/multi';
      tab.className = 'tab-btn tab-inactive';
      tab.textContent = '🖥️ Multi Session';
      nav.appendChild(tab);
    }
    setLinkSid(tab);
    return tab;
  }

  async function refreshSessions() {
    try {
      const res = await origFetch('/api/sessions?active=1', { cache: 'no-store' });
      const d = await res.json();
      const tab = ensureMultiTab();
      if (tab) {
        const n = (d.sessions || []).length;
        tab.style.display = '';
        tab.textContent = '🖥️ Multi Session' + (n > 1 ? ' (' + n + ')' : '');
      }
      try {
        window.dispatchEvent(new CustomEvent('stuxnet:sessions', { detail: d }));
      } catch (e) {}
      return d;
    } catch (e) {
      return null;
    }
  }

  window.MS = {
    get sid() { return sid; },
    setSid: function (s) {
      const v = String(s || '');
      sid = /^[A-Za-z0-9_.-]{1,64}$/.test(v) ? v : '';
      updateLinks();
    },
    api: withSidUrl,
    rawFetch: origFetch,
    refreshSessions: refreshSessions,
    updateLinks: updateLinks
  };

  function boot() {
    updateLinks();
    ensureMultiTab();
    ensureAccountTab();
    ensureLogoutButton();
    refreshSessions();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
  setInterval(refreshSessions, 3000);
})();
