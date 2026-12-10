// Fleet Manager page helpers. Progressive enhancement only: every form works
// without JavaScript, and the server checks every rule again.
(function () {
  'use strict';

  var MINUS = '−';
  var DAY_MS = 24 * 3600 * 1000;

  function formatKes(minor) {
    var sign = minor < 0 ? MINUS : '';
    var abs = Math.abs(minor);
    var whole = Math.floor(abs / 100).toLocaleString('en-KE');
    var cents = abs % 100;
    return sign + 'KES ' + whole + (cents ? '.' + String(cents).padStart(2, '0') : '');
  }

  function parseKes(text) {
    var clean = String(text || '').replace(/[,\s]/g, '').replace(/^KES/i, '');
    if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
    var parts = clean.split('.');
    var minor = Number(parts[0]) * 100 + Number((parts[1] || '').padEnd(2, '0'));
    return minor > 0 && Number.isSafeInteger(minor) ? minor : null;
  }

  function formatDuration(ms) {
    var sign = ms < 0 ? MINUS : '';
    var mins = Math.floor(Math.abs(ms) / 60000);
    var d = Math.floor(mins / 1440); mins -= d * 1440;
    var h = Math.floor(mins / 60); var m = mins - h * 60;
    if (d > 0) return sign + d + ' d ' + h + ' h';
    if (h > 0) return sign + h + ' h ' + m + ' m';
    return sign + m + ' m';
  }

  // datetime-local values are Nairobi time (UTC+3, no daylight saving).
  function fromNairobiLocal(value) {
    if (!value) return null;
    var d = new Date(value + ':00+03:00');
    return isNaN(d.getTime()) ? null : d;
  }

  function daysChargedAt(start, returned, graceMinutes) {
    var elapsed = returned - start - graceMinutes * 60000;
    return Math.max(1, Math.floor(elapsed / DAY_MS) + 1);
  }

  window.Fleet = { formatKes: formatKes, parseKes: parseKes, formatDuration: formatDuration };

  // Service worker: offline shell and owner push alerts.
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});
    });
  }

  // Sidebar: slides over the page on small screens, collapses on large ones.
  var shell = document.getElementById('shell');
  var backdrop = document.getElementById('sidebar-backdrop');
  if (shell) {
    var wide = window.matchMedia('(min-width: 900px)');
    try { if (localStorage.getItem('sidebar') === 'collapsed') shell.classList.add('collapsed'); } catch (e) {}
    var closeMobile = function () {
      shell.classList.remove('open');
      if (backdrop) backdrop.hidden = true;
    };
    document.addEventListener('click', function (e) {
      if (!e.target.closest('[data-sidebar-toggle]')) return;
      if (wide.matches) {
        var collapsed = shell.classList.toggle('collapsed');
        try { localStorage.setItem('sidebar', collapsed ? 'collapsed' : 'open'); } catch (err) {}
        setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 250);
      } else if (shell.classList.contains('open')) {
        closeMobile();
      } else {
        shell.classList.add('open');
        if (backdrop) backdrop.hidden = false;
      }
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeMobile(); });
    wide.addEventListener('change', closeMobile);
  }

  // Dashboard numbers count up from zero when the page opens.
  var calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!calm) {
    document.querySelectorAll('.tile-value[data-stat]').forEach(function (el) {
      var target = parseInt(el.textContent, 10);
      if (!(target > 0) || String(target) !== el.textContent.trim()) return;
      var t0 = null, ms = 700;
      el.textContent = '0';
      var step = function (t) {
        if (t0 === null) t0 = t;
        var p = Math.min(1, (t - t0) / ms);
        el.textContent = String(Math.round(target * (1 - Math.pow(1 - p, 3))));
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }

  // Password boxes: a button to show or hide what was typed.
  var EYE = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  var EYE_OFF = '<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.6 5.1A10.6 10.6 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.2"/><path d="M6.6 6.6C3.7 8.5 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/><path d="M3 3l18 18"/></svg>';
  document.querySelectorAll('input[type=password]').forEach(function (input) {
    var wrap = document.createElement('span');
    wrap.className = 'pw-wrap';
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'pw-toggle';
    btn.setAttribute('aria-controls', input.id);
    var show = function (visible) {
      input.type = visible ? 'text' : 'password';
      btn.innerHTML = visible ? EYE_OFF : EYE;
      btn.setAttribute('aria-pressed', visible ? 'true' : 'false');
      btn.setAttribute('aria-label', visible ? 'Hide password' : 'Show password');
      btn.title = visible ? 'Hide password' : 'Show password';
    };
    show(false);
    btn.addEventListener('click', function () {
      var start = input.selectionStart, end = input.selectionEnd;
      show(input.type === 'password');
      input.focus();
      try { input.setSelectionRange(start, end); } catch (e) {}
    });
    wrap.appendChild(btn);
    // Hide it again before sending, so the browser never stores it as plain text.
    if (input.form) input.form.addEventListener('submit', function () { show(false); });
  });

  // Offline banner.
  var banner = document.getElementById('offline-banner');
  function syncOnline() { if (banner) banner.classList.toggle('hidden', navigator.onLine); }
  window.addEventListener('online', syncOnline);
  window.addEventListener('offline', syncOnline);
  syncOnline();

  // Disable submit buttons while a form is being sent (no double submits).
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      e.preventDefault();
      return;
    }
    form.querySelectorAll('button[type=submit], button:not([type])').forEach(function (b) {
      if (b.dataset.busy) b.textContent = b.dataset.busy;
      setTimeout(function () { b.disabled = true; }, 0);
    });
  });

  // Filters that apply as soon as they change.
  document.addEventListener('change', function (e) {
    if (e.target.matches('[data-autosubmit]') && e.target.form) e.target.form.submit();
  });

  // Coming back with the Back button: buttons work again.
  window.addEventListener('pageshow', function (e) {
    if (e.persisted) document.querySelectorAll('button:disabled[data-busy]').forEach(function (b) { b.disabled = false; });
  });

  // Signing out: drop every cache this site keeps on the device.
  var logout = document.getElementById('logout-form');
  if (logout && 'caches' in window) {
    logout.addEventListener('submit', function () {
      caches.keys().then(function (keys) { keys.forEach(function (k) { caches.delete(k); }); });
    });
  }

  // Dialogs: <button data-open="id"> and <button data-close>.
  document.addEventListener('click', function (e) {
    var opener = e.target.closest('[data-open]');
    if (opener) {
      var dlg = document.getElementById(opener.dataset.open);
      if (dlg && dlg.showModal) { dlg.showModal(); e.preventDefault(); }
      return;
    }
    var closer = e.target.closest('[data-close]');
    if (closer) {
      var d = closer.closest('dialog');
      if (d) { d.close(); e.preventDefault(); }
    }
  });
  var autoOpen = document.querySelector('dialog[data-auto-open]');
  if (autoOpen && autoOpen.showModal) autoOpen.showModal();

  // Live countdown for hire time (the server recalculates on every load).
  function tick() {
    var now = Date.now();
    document.querySelectorAll('.js-countdown').forEach(function (el) {
      var until = new Date(el.dataset.paidUntil).getTime();
      var grace = Number(el.dataset.graceMinutes) * 60000;
      var left = until - now;
      el.classList.remove('text-amber', 'text-red');
      if (left > 0) {
        el.textContent = formatDuration(left) + ' left';
      } else if (left + grace > 0) {
        el.textContent = 'Due back, ' + formatDuration(left + grace) + ' of grace left';
        el.classList.add('text-amber');
      } else {
        el.textContent = 'Overdue by ' + formatDuration(-left);
        el.classList.add('text-red');
      }
    });
  }
  if (document.querySelector('.js-countdown')) setInterval(tick, 30000);

  // New hire: rate hint, payment preview and the "record now" switch.
  var rates = document.getElementById('vehicle-rates');
  if (rates) {
    var rateMap = JSON.parse(rates.textContent);
    var vehicle = document.getElementById('id_vehicle');
    var amount = document.getElementById('id_amount');
    var withPay = document.getElementById('id_with_payment');
    var hint = document.getElementById('rate-hint');
    var cover = document.getElementById('payment-cover');
    var payBox = document.getElementById('payment-fields');
    var noPay = document.getElementById('no-payment-note');
    var update = function () {
      var rate = vehicle && rateMap[vehicle.value];
      if (hint) hint.textContent = rate ? 'Daily rate ' + formatKes(rate) : (vehicle && vehicle.value ? 'No daily rate set yet' : '');
      var minor = amount ? parseKes(amount.value) : null;
      if (cover) {
        if (rate && minor) {
          var days = Math.floor(minor / rate), rest = minor % rate;
          cover.textContent = 'Covers ' + days + ' day' + (days === 1 ? '' : 's') +
            (rest > 0 ? ', with ' + formatKes(rest) + ' held as credit.' : '.');
        } else {
          cover.textContent = '';
        }
      }
      if (withPay && payBox) {
        payBox.classList.toggle('hidden', !withPay.checked);
        if (noPay) noPay.classList.toggle('hidden', withPay.checked);
      }
    };
    [vehicle, amount, withPay].forEach(function (el) { if (el) { el.addEventListener('input', update); el.addEventListener('change', update); } });
    update();
  }

  // Hire detail: what a new payment does, and what a return would cost.
  var hireData = document.getElementById('hire-data');
  if (hireData) {
    var h = JSON.parse(hireData.textContent);
    var payAmount = document.getElementById('id_amount');
    var payPreview = document.getElementById('payment-preview');
    if (payAmount && payPreview) {
      var showPay = function () {
        var minor = parseKes(payAmount.value);
        if (!minor) { payPreview.textContent = ''; return; }
        var total = h.total_paid + minor;
        payPreview.textContent = 'With this payment: ' + Math.floor(total / h.rate) + ' days paid, ' +
          formatKes(total % h.rate) + ' credit.';
      };
      payAmount.addEventListener('input', showPay);
      showPay();
    }
    var retInput = document.getElementById('id_returned_at');
    var retPreview = document.getElementById('return-preview');
    if (retInput && retPreview) {
      var showRet = function () {
        var at = fromNairobiLocal(retInput.value);
        var start = new Date(h.start_at);
        if (!at || at <= start) { retPreview.textContent = 'The return must be after the start.'; return; }
        var days = daysChargedAt(start, at, h.grace_minutes);
        var balance = days * h.rate - h.total_paid;
        retPreview.textContent = days + ' day' + (days === 1 ? '' : 's') + ' charged. ' +
          (balance > 0 ? 'The client owes ' + formatKes(balance) + '.' :
           balance < 0 ? formatKes(-balance) + ' credit is due back to the client.' : 'Fully paid.');
      };
      retInput.addEventListener('input', showRet);
      showRet();
    }
  }

  // Settings: owner push alerts on this device.
  var pushBox = document.getElementById('push-controls');
  if (pushBox) {
    var key = pushBox.dataset.vapidKey;
    var btn = document.getElementById('push-toggle');
    var status = document.getElementById('push-status');
    var csrf = (document.querySelector('[name=csrfmiddlewaretoken]') || {}).value;
    var isIos = /iPad|iPhone|iPod/.test(navigator.userAgent);
    var standalone = window.matchMedia('(display-mode: standalone)').matches;
    var say = function (t) { if (status) status.textContent = t; };
    var toBytes = function (b64) {
      var pad = '='.repeat((4 - (b64.length % 4)) % 4);
      var raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
      var out = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
      return out;
    };
    var post = function (url, body) {
      return fetch(url, {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: JSON.stringify(body)
      }).then(function (r) { if (!r.ok) throw new Error('The server refused the request.'); });
    };
    if (!key) {
      say('Push is not configured on the server yet (VAPID keys). SMS alerts still work.');
    } else if (isIos && !standalone) {
      say('On iPhone, add this app to your Home Screen first (Share, then Add to Home Screen), then open it from there.');
    } else if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
      say('This browser cannot receive push notifications. SMS alerts still work.');
    } else if (btn) {
      btn.classList.remove('hidden');
      navigator.serviceWorker.ready.then(function (reg) {
        return reg.pushManager.getSubscription().then(function (sub) {
          var on = !!sub;
          var label = function () { btn.textContent = on ? 'Turn off alerts on this device' : 'Turn on alerts on this device'; };
          label();
          btn.addEventListener('click', function () {
            btn.disabled = true;
            var work = on
              ? reg.pushManager.getSubscription().then(function (s) {
                  if (!s) return;
                  return post(pushBox.dataset.unsubscribeUrl, { endpoint: s.endpoint }).then(function () { return s.unsubscribe(); });
                }).then(function () { on = false; say('Alerts are off on this device.'); })
              : Notification.requestPermission().then(function (p) {
                  if (p !== 'granted') throw new Error('Notifications were not allowed.');
                  return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toBytes(key) });
                }).then(function (s) { return post(pushBox.dataset.subscribeUrl, s.toJSON()); })
                  .then(function () { on = true; say('Alerts are on for this device.'); });
            work.catch(function (err) { say(err.message || String(err)); })
              .then(function () { btn.disabled = false; label(); });
          });
        });
      });
    }
  }
})();
