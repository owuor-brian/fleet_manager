import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { GeoJSON, MapContainer, Marker, Popup, TileLayer, useMap } from 'react-leaflet';
import { Badge, Card, ErrorText, Notice, PageHeader } from '../components/ui';
import { formatNairobi } from '../lib/format';
import { STATE_LABEL } from '../lib/hireTime';
import { NAIROBI_CENTER, TILE_ATTRIBUTION, TILE_URL, vehicleIcon } from '../lib/map';
import { supabase } from '../lib/supabase';
import type { VehicleLive } from '../lib/types';
import { useData } from '../lib/useData';

function FlyTo({ target }: { target: [number, number] | null }) {
  const map = useMap();
  useEffect(() => {
    if (target) map.flyTo(target, 15, { duration: 0.6 });
  }, [target, map]);
  return null;
}

export function MapPage() {
  const live = useData(() => supabase.from('vehicle_live').select('*').order('plate'));
  const fence = useData(() => supabase.from('active_geofence').select('*').maybeSingle());
  const [vehicles, setVehicles] = useState<VehicleLive[]>([]);
  const [focus, setFocus] = useState<[number, number] | null>(null);

  useEffect(() => {
    if (live.data) setVehicles(live.data as VehicleLive[]);
  }, [live.data]);

  // Live updates (FR-G5): move markers as positions arrive; reload on breach changes.
  useEffect(() => {
    const ch = supabase
      .channel('live-map')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'vehicle_geo_state' }, (payload) => {
        const row = payload.new as Partial<VehicleLive> & { vehicle_id: string };
        setVehicles((prev) => prev.map((v) => (v.vehicle_id === row.vehicle_id
          ? { ...v, lat: row.lat ?? v.lat, lon: row.lon ?? v.lon, recorded_at: row.recorded_at ?? v.recorded_at,
              speed_kph: row.speed_kph ?? v.speed_kph, geo_state: row.geo_state ?? v.geo_state, is_stale: false }
          : v)));
      })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'breaches' }, () => live.reload())
      .subscribe();
    // Stale flags depend on time passing, so refresh them every minute.
    const t = setInterval(() => live.reload(), 60_000);
    return () => {
      supabase.removeChannel(ch);
      clearInterval(t);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const placed = useMemo(() => vehicles.filter((v) => v.lat !== null && v.lon !== null), [vehicles]);
  const sorted = useMemo(
    () => [...vehicles].sort((a, b) => Number(!!b.alert_breach_id) - Number(!!a.alert_breach_id) || a.plate.localeCompare(b.plate)),
    [vehicles],
  );
  const geojson = (fence.data as { geojson?: GeoJSON.GeoJsonObject } | null)?.geojson;

  return (
    <>
      <PageHeader title="Live map" subtitle="Vehicles update as positions arrive." />
      <ErrorText>{live.error || fence.error}</ErrorText>
      {!fence.loading && !geojson && (
        <div className="mb-3"><Notice tone="warn">No city boundary is set, so breaches cannot be detected. <Link to="/geofence" className="underline">Draw it now</Link>.</Notice></div>
      )}
      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <div className="h-[60vh] overflow-hidden rounded-xl border border-slate-200 lg:h-[75vh]">
          <MapContainer center={NAIROBI_CENTER} zoom={11} className="h-full w-full">
            <TileLayer url={TILE_URL} attribution={TILE_ATTRIBUTION} />
            {geojson && <GeoJSON key={JSON.stringify(geojson).length} data={geojson} style={{ color: '#0f172a', weight: 2, fillOpacity: 0.04 }} />}
            {placed.map((v) => (
              <Marker
                key={v.vehicle_id}
                position={[v.lat!, v.lon!]}
                icon={vehicleIcon(v.plate, v.alert_breach_id ? 'alert' : v.is_stale ? 'stale' : 'ok')}
              >
                <Popup>
                  <div className="space-y-0.5 text-sm">
                    <div className="font-semibold">{v.plate} · {v.make} {v.model}</div>
                    {v.client_name && <div>{v.client_name} · {v.client_phone}</div>}
                    {v.hire_state && <div>Hire: {STATE_LABEL[v.hire_state]}</div>}
                    <div>{v.speed_kph != null ? `${v.speed_kph} km/h` : 'Speed unknown'}{v.ignition != null && ` · ignition ${v.ignition ? 'on' : 'off'}`}</div>
                    <div>Last update {formatNairobi(v.recorded_at)}</div>
                    {v.alert_breach_id && <Link to="/alerts" className="font-semibold text-red-700 underline">Boundary alert</Link>}
                  </div>
                </Popup>
              </Marker>
            ))}
            <FlyTo target={focus} />
          </MapContainer>
        </div>
        <Card title="Vehicles">
          <ul className="max-h-[70vh] divide-y divide-slate-100 overflow-y-auto">
            {sorted.map((v) => (
              <li key={v.vehicle_id}>
                <button
                  className="flex w-full items-center justify-between gap-2 py-2.5 text-left disabled:opacity-60"
                  disabled={v.lat === null}
                  onClick={() => v.lat !== null && setFocus([v.lat, v.lon!])}
                >
                  <div>
                    <div className="font-medium">{v.plate}</div>
                    <div className="text-xs text-slate-500">
                      {!v.gps_device_id ? 'No tracker' : v.recorded_at ? `Updated ${formatNairobi(v.recorded_at)}` : 'No position yet'}
                    </div>
                  </div>
                  <div className="flex gap-1">
                    {v.alert_breach_id && <Badge tone="red">{v.alert_closed_at ? 'Back inside' : 'Outside'}</Badge>}
                    {v.gps_device_id && v.is_stale && <Badge>Stale</Badge>}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
