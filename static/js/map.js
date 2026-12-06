// Owner live map (FR-G5): markers move as positions arrive, by polling a
// small JSON endpoint every few seconds. Location data is never cached.
(function () {
  'use strict';
  var el = document.getElementById('live-map');
  if (!el || !window.L) return;

  var cfg = JSON.parse(document.getElementById('map-config').textContent);
  var map = L.map(el).setView([-1.2921, 36.8219], 11);
  L.tileLayer(cfg.tile_url, { attribution: cfg.tile_attribution, maxZoom: 19 }).addTo(map);

  var fenceLayer = null;
  var markers = {};
  var list = document.getElementById('vehicle-list');
  var countEl = document.getElementById('nav-alert-count');

  function text(tag, value, cls) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    n.textContent = value == null ? '' : String(value);
    return n;
  }

  function badge(label, tone) { return text('span', label, 'badge ' + tone); }

  function kind(v) { return v.alert_breach_id ? 'alert' : v.is_stale ? 'stale' : 'ok'; }

  function icon(v) {
    var div = document.createElement('div');
    div.className = 'vehicle-marker ' + kind(v);
    div.textContent = (v.alert_breach_id ? '⚠ ' : '') + v.plate;
    return L.divIcon({ className: '', html: div.outerHTML, iconSize: [0, 0] });
  }

  function popup(v) {
    var box = document.createElement('div');
    box.className = 'small';
    box.appendChild(text('div', v.plate + ' · ' + v.make + ' ' + v.model, 'strong'));
    if (v.client_name) box.appendChild(text('div', v.client_name + ' · ' + (v.client_phone || '')));
    if (v.hire_state) box.appendChild(text('div', 'Hire: ' + v.hire_state));
    var speed = v.speed_kph != null ? v.speed_kph + ' km/h' : 'Speed unknown';
    if (v.ignition != null) speed += ' · ignition ' + (v.ignition ? 'on' : 'off');
    box.appendChild(text('div', speed));
    box.appendChild(text('div', 'Last update ' + (v.recorded_label || '—')));
    if (v.alert_breach_id) {
      var a = text('a', 'Boundary alert', 'text-red strong underline');
      a.href = cfg.alerts_url;
      box.appendChild(a);
    }
    return box;
  }

  function drawFence(geojson) {
    var key = geojson ? JSON.stringify(geojson) : '';
    if (fenceLayer && fenceLayer._key === key) return;
    if (fenceLayer) map.removeLayer(fenceLayer);
    fenceLayer = null;
    if (geojson) {
      fenceLayer = L.geoJSON(geojson, { style: { color: '#0f172a', weight: 2, fillOpacity: 0.04 } }).addTo(map);
      fenceLayer._key = key;
    }
  }

  function render(data) {
    drawFence(data.geofence);
    var seen = {};
    data.vehicles.forEach(function (v) {
      if (v.lat == null || v.lon == null) return;
      seen[v.vehicle_id] = true;
      var m = markers[v.vehicle_id];
      if (!m) {
        m = L.marker([v.lat, v.lon], { icon: icon(v) }).addTo(map);
        markers[v.vehicle_id] = m;
      } else {
        m.setLatLng([v.lat, v.lon]);
        m.setIcon(icon(v));
      }
      m.bindPopup(popup(v));
    });
    Object.keys(markers).forEach(function (id) {
      if (!seen[id]) { map.removeLayer(markers[id]); delete markers[id]; }
    });

    if (list) {
      list.replaceChildren();
      data.vehicles.forEach(function (v) {
        var li = document.createElement('li');
        var b = document.createElement('button');
        b.type = 'button';
        b.disabled = v.lat == null;
        var left = document.createElement('div');
        left.appendChild(text('div', v.plate, 'strong'));
        left.appendChild(text('div', !v.gps_device_id ? 'No tracker' : v.recorded_label ? 'Updated ' + v.recorded_label : 'No position yet', 'xsmall muted'));
        var right = document.createElement('div');
        right.className = 'row';
        if (v.alert_breach_id) right.appendChild(badge(v.alert_closed ? 'Back inside' : 'Outside', 'badge-red'));
        if (v.gps_device_id && v.is_stale) right.appendChild(badge('Stale', 'badge-slate'));
        b.appendChild(left);
        b.appendChild(right);
        b.addEventListener('click', function () {
          if (v.lat != null) { map.flyTo([v.lat, v.lon], 15, { duration: 0.6 }); if (markers[v.vehicle_id]) markers[v.vehicle_id].openPopup(); }
        });
        li.appendChild(b);
        list.appendChild(li);
      });
    }
    if (countEl) {
      countEl.textContent = data.alerts;
      countEl.classList.toggle('hidden', !data.alerts);
    }
  }

  var initial = JSON.parse(document.getElementById('map-initial').textContent);
  render(initial);
  if (fenceLayer) {
    try { map.fitBounds(fenceLayer.getBounds(), { padding: [20, 20] }); } catch (e) { /* empty fence */ }
  }

  var busy = false;
  function poll() {
    if (busy || document.hidden) return;
    busy = true;
    fetch(cfg.live_url, { credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
      .then(function (r) { if (r.status === 401 || r.status === 403 || r.redirected) { window.location.reload(); } return r.json(); })
      .then(render)
      .catch(function () {})
      .then(function () { busy = false; });
  }
  setInterval(poll, cfg.poll_ms || 5000);
  document.addEventListener('visibilitychange', poll);
})();
