import '@geoman-io/leaflet-geoman-free';
import '@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css';
import L from 'leaflet';
import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { MapContainer, TileLayer, useMap } from 'react-leaflet';
import { Button, Card, ErrorText, Field, Input, Notice, PageHeader } from '../components/ui';
import { formatNairobi } from '../lib/format';
import { NAIROBI_CENTER, TILE_ATTRIBUTION, TILE_URL } from '../lib/map';
import { friendlyError, supabase } from '../lib/supabase';

type Geometry = GeoJSON.Polygon | GeoJSON.MultiPolygon;

/** Pulls a polygon or multipolygon out of a GeoJSON file's contents. */
export function extractBoundary(json: any): Geometry {
  const geoms: Geometry[] = [];
  const visit = (g: any) => {
    if (!g) return;
    if (g.type === 'FeatureCollection') g.features.forEach((f: any) => visit(f.geometry));
    else if (g.type === 'Feature') visit(g.geometry);
    else if (g.type === 'GeometryCollection') g.geometries.forEach(visit);
    else if (g.type === 'Polygon' || g.type === 'MultiPolygon') geoms.push(g);
  };
  visit(json);
  if (geoms.length === 0) throw new Error('The file has no polygon in it.');
  if (geoms.length === 1) return geoms[0];
  return {
    type: 'MultiPolygon',
    coordinates: geoms.flatMap((g) => (g.type === 'Polygon' ? [g.coordinates] : g.coordinates)),
  };
}

/** Holds the editable boundary layer and the Geoman toolbar. */
function Editor({ initial, layerRef }: { initial: Geometry | null; layerRef: React.MutableRefObject<L.FeatureGroup | null> }) {
  const map = useMap();
  useEffect(() => {
    const group = new L.FeatureGroup().addTo(map);
    layerRef.current = group;
    if (initial) {
      L.geoJSON(initial as GeoJSON.GeoJsonObject).eachLayer((l) => group.addLayer(l));
      map.fitBounds(group.getBounds(), { padding: [20, 20] });
    }
    map.pm.setGlobalOptions({ layerGroup: group, snappable: true, allowSelfIntersection: false });
    map.pm.addControls({
      position: 'topleft',
      drawMarker: false, drawCircleMarker: false, drawPolyline: false, drawRectangle: false,
      drawCircle: false, drawText: false, cutPolygon: false, rotateMode: false,
    });
    map.on('pm:create', (e: any) => group.addLayer(e.layer));
    return () => {
      map.pm.removeControls();
      map.off('pm:create');
      group.remove();
    };
  }, [initial, map, layerRef]);
  return null;
}

export function GeofencePage() {
  const [initial, setInitial] = useState<Geometry | null>(null);
  const [meta, setMeta] = useState<{ name: string; created_at: string } | null>(null);
  const [name, setName] = useState('Nairobi');
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const [busy, setBusy] = useState(false);
  const layerRef = useRef<L.FeatureGroup | null>(null);

  useEffect(() => {
    supabase.from('active_geofence').select('*').maybeSingle().then(({ data, error }) => {
      if (error) setError(friendlyError(error));
      if (data) {
        setInitial(data.geojson as Geometry);
        setMeta({ name: data.name, created_at: data.created_at });
        setName(data.name);
      }
    });
  }, []);

  const currentGeometry = (): Geometry | null => {
    const group = layerRef.current;
    if (!group) return null;
    const fc = group.toGeoJSON() as GeoJSON.FeatureCollection;
    try { return extractBoundary(fc); } catch { return null; }
  };

  const save = async () => {
    setError('');
    setSaved('');
    const geometry = currentGeometry();
    if (!geometry) return setError('Draw the boundary first, or import a GeoJSON file.');
    setBusy(true);
    const { error } = await supabase.rpc('set_geofence', { p_name: name, p_geojson: geometry });
    setBusy(false);
    if (error) return setError(friendlyError(error));
    setSaved('Boundary saved. New positions are checked against it from now on.');
    setMeta({ name, created_at: new Date().toISOString() });
  };

  const importFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    try {
      const geometry = extractBoundary(JSON.parse(await file.text()));
      setInitial(geometry);
      setSaved('');
      setError('');
    } catch (err) {
      setError(`Could not read that file: ${(err as Error).message}`);
    }
  };

  return (
    <>
      <PageHeader
        title="City boundary"
        subtitle={meta ? `Current: ${meta.name}, saved ${formatNairobi(meta.created_at)}` : 'No boundary saved yet.'}
      />
      <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
        <div className="h-[65vh] overflow-hidden rounded-xl border border-slate-200">
          <MapContainer center={NAIROBI_CENTER} zoom={10} className="h-full w-full">
            <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} />
            <Editor initial={initial} layerRef={layerRef} />
          </MapContainer>
        </div>
        <Card title="Edit">
          <div className="space-y-3 text-sm">
            <p>Use the polygon tool to draw the boundary, or the edit tool to move its corners. You can also import a GeoJSON file.</p>
            <Field label="Import GeoJSON">
              <Input type="file" accept=".geojson,.json,application/geo+json,application/json" onChange={importFile} />
            </Field>
            <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
            <ErrorText>{error}</ErrorText>
            {saved && <Notice>{saved}</Notice>}
            <Button onClick={save} disabled={busy} className="w-full">{busy ? 'Saving…' : 'Save boundary'}</Button>
            <p className="text-xs text-slate-500">Every saved version is kept and recorded in the audit log.</p>
          </div>
        </Card>
      </div>
    </>
  );
}
