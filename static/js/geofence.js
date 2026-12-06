// Boundary editor (FR-F1): draw or edit the polygon with Geoman, or import a
// GeoJSON file. The server validates the shape again before saving.
(function () {
  'use strict';
  var el = document.getElementById('fence-map');
  if (!el || !window.L) return;

  var cfg = JSON.parse(document.getElementById('map-config').textContent);
  var initial = JSON.parse(document.getElementById('fence-initial').textContent);
  var map = L.map(el).setView([-1.2921, 36.8219], 10);
  L.tileLayer(cfg.tile_url, { attribution: cfg.tile_attribution, maxZoom: 19 }).addTo(map);

  var group = new L.FeatureGroup().addTo(map);
  var errorBox = document.getElementById('fence-error');

  function showError(msg) {
    if (!errorBox) return;
    errorBox.textContent = msg || '';
    errorBox.classList.toggle('hidden', !msg);
  }

  function polygonsOf(json) {
    var out = [];
    (function visit(g) {
      if (!g) return;
      if (g.type === 'FeatureCollection') (g.features || []).forEach(function (f) { visit(f.geometry); });
      else if (g.type === 'Feature') visit(g.geometry);
      else if (g.type === 'GeometryCollection') (g.geometries || []).forEach(visit);
      else if (g.type === 'Polygon') out.push(g.coordinates);
      else if (g.type === 'MultiPolygon') out = out.concat(g.coordinates);
    })(json);
    return out;
  }

  function load(geojson) {
    group.clearLayers();
    if (!geojson) return;
    L.geoJSON(geojson).eachLayer(function (l) { group.addLayer(l); });
    try { map.fitBounds(group.getBounds(), { padding: [20, 20] }); } catch (e) { /* no bounds */ }
  }

  load(initial);
  if (map.pm) {
    map.pm.setGlobalOptions({ layerGroup: group, snappable: true, allowSelfIntersection: false });
    map.pm.addControls({
      position: 'topleft',
      drawMarker: false, drawCircleMarker: false, drawPolyline: false, drawRectangle: false,
      drawCircle: false, drawText: false, cutPolygon: false, rotateMode: false
    });
    map.on('pm:create', function (e) { group.addLayer(e.layer); });
  }

  var file = document.getElementById('fence-file');
  if (file) {
    file.addEventListener('change', function () {
      var f = file.files && file.files[0];
      file.value = '';
      if (!f) return;
      f.text().then(function (t) {
        var polys = polygonsOf(JSON.parse(t));
        if (!polys.length) throw new Error('The file has no polygon in it.');
        load(polys.length === 1 ? { type: 'Polygon', coordinates: polys[0] } : { type: 'MultiPolygon', coordinates: polys });
        showError('');
      }).catch(function (err) { showError('Could not read that file: ' + (err.message || err)); });
    });
  }

  var form = document.getElementById('fence-form');
  if (form) {
    form.addEventListener('submit', function (e) {
      var polys = polygonsOf(group.toGeoJSON());
      if (!polys.length) {
        e.preventDefault();
        e.stopImmediatePropagation();
        showError('Draw the boundary first, or import a GeoJSON file.');
        return;
      }
      form.querySelector('[name=geojson]').value = JSON.stringify(
        polys.length === 1 ? { type: 'Polygon', coordinates: polys[0] } : { type: 'MultiPolygon', coordinates: polys }
      );
    }, true);
  }
})();
