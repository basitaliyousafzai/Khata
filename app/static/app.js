/* Shared client-side helpers for Khata App */
(function () {
  window.KHATA = window.KHATA || {};

  function getCookie(name) {
    const m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
    return m ? decodeURIComponent(m[1]) : '';
  }

  window.apiFetch = async function (url, options = {}) {
    const opts = Object.assign({ method: 'GET', headers: {} }, options);
    opts.headers = Object.assign({}, opts.headers);
    const method = (opts.method || 'GET').toUpperCase();
    if (method !== 'GET' && method !== 'HEAD') {
      const csrf = getCookie('khata_csrf');
      if (csrf) opts.headers['X-CSRF-Token'] = csrf;
    }
    if (opts.body && !(opts.body instanceof FormData) && typeof opts.body === 'object') {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(url, opts);
    if (resp.status === 401 && !url.includes('/api/auth/')) {
      window.location.href = '/login';
      throw new Error('Session expired. Please log in again.');
    }
    let data = null;
    const ct = resp.headers.get('content-type') || '';
    if (ct.includes('application/json')) {
      data = await resp.json();
    } else {
      data = await resp.text();
    }
    if (!resp.ok) {
      const msg = (data && data.detail) ? (Array.isArray(data.detail) ? data.detail.map(d => d.msg).join(', ') : data.detail) : `Request failed (${resp.status})`;
      throw new Error(msg);
    }
    return data;
  };

  window.formatMoney = function (val, includeSymbol = true) {
    const n = Number(val || 0);
    const neg = n < 0;
    const abs = Math.abs(Math.round(n * 100) / 100);
    const isWhole = Math.abs(abs - Math.floor(abs)) < 0.001;
    const parts = abs.toFixed(isWhole ? 0 : 2).split('.');
    let intPart = parts[0];
    const style = (window.KHATA.numberFormat || 'south_asian');
    if (style === 'south_asian' && intPart.length > 3) {
      const last3 = intPart.slice(-3);
      let rest = intPart.slice(0, -3);
      const groups = [];
      while (rest.length > 2) {
        groups.unshift(rest.slice(-2));
        rest = rest.slice(0, -2);
      }
      if (rest) groups.unshift(rest);
      intPart = groups.join(',') + ',' + last3;
    } else {
      intPart = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    }
    const formatted = parts.length > 1 ? `${intPart}.${parts[1]}` : intPart;
    const sym = includeSymbol ? (window.KHATA.currencySymbol || 'Rs.') + ' ' : '';
    return (neg ? '-' : '') + sym + formatted;
  };

  window.formatDate = function (iso) {
    if (!iso) return '-';
    const clean = String(iso).slice(0, 10);
    const m = clean.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) return iso;
    const fmt = window.KHATA.dateFormat || 'DD-MM-YYYY';
    if (fmt === 'YYYY-MM-DD') return `${m[1]}-${m[2]}-${m[3]}`;
    if (fmt === 'MM-DD-YYYY') return `${m[2]}-${m[3]}-${m[1]}`;
    return `${m[3]}-${m[2]}-${m[1]}`;
  };

  window.todayISO = function () {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${y}-${m}-${day}`;
  };

  window.toast = function (message, type = 'success') {
    window.dispatchEvent(new CustomEvent('khata-toast', { detail: { message, type } }));
  };

  window.copyText = async function (text) {
    try {
      await navigator.clipboard.writeText(text);
      window.toast('Copied to clipboard!', 'success');
    } catch (e) {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      window.toast('Copied to clipboard!', 'success');
    }
  };

  window.sharePdfOnWhatsApp = async function (pdfUrl, waUrl, message, fileName) {
    // 1. Try native mobile Web Share API with PDF file when supported
    if (navigator.canShare && navigator.share) {
      try {
        const resp = await fetch(pdfUrl);
        const blob = await resp.blob();
        const file = new File([blob], fileName || 'khata_statement.pdf', { type: 'application/pdf' });
        if (navigator.canShare({ files: [file] })) {
          await navigator.share({ title: 'Khata Statement', text: message, files: [file] });
          return true;
        }
      } catch (e) {
        // User canceled or unsupported; fall back to download + wa.me
      }
    }
    // 2. Desktop fallback: download PDF + open wa.me link
    const a = document.createElement('a');
    a.href = pdfUrl;
    a.download = fileName || 'khata_statement.pdf';
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.open(waUrl, '_blank', 'noopener');
    window.toast('PDF downloaded! Attach the downloaded PDF in WhatsApp.', 'info');
    return false;
  };

  window.confirmAction = function (message, title = 'Confirm Action') {
    return new Promise((resolve) => {
      window.dispatchEvent(new CustomEvent('khata-confirm', { detail: { title, message, resolve } }));
    });
  };

  // Dark mode initialization
  if (localStorage.getItem('khata_theme') === 'dark') {
    document.documentElement.classList.add('dark');
  }
  window.toggleTheme = function () {
    const isDark = document.documentElement.classList.toggle('dark');
    localStorage.setItem('khata_theme', isDark ? 'dark' : 'light');
  };

  window.doLogout = async function () {
    try {
      await window.apiFetch('/api/auth/logout', { method: 'POST' });
    } catch (e) {}
    window.location.href = '/login';
  };

  window.syncSupabaseNow = async function () {
    try {
      window.toast('Syncing with Supabase...', 'info');
      const res = await window.apiFetch('/api/settings/supabase/sync', { method: 'POST' });
      window.toast(res.message || 'Synced!', res.ok ? 'success' : 'warning');
      setTimeout(() => window.location.reload(), 900);
    } catch (e) {
      window.toast('Sync failed: ' + e.message, 'error');
    }
  };
})();
