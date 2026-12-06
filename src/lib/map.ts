import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

export const NAIROBI_CENTER: [number, number] = [-1.2921, 36.8219];

// Use a commercial tile provider in production (e.g. MapTiler or Stadia):
// the public OpenStreetMap servers are for light use only.
export const TILE_URL =
  (import.meta.env.VITE_TILE_URL as string | undefined) ?? 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
export const TILE_ATTRIBUTION =
  (import.meta.env.VITE_TILE_ATTRIBUTION as string | undefined) ??
  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';

export function vehicleIcon(label: string, kind: 'ok' | 'stale' | 'alert') {
  const safe = label.replace(/[<>&"]/g, '');
  return L.divIcon({
    className: '',
    html: `<div class="vehicle-marker ${kind}">${kind === 'alert' ? '⚠ ' : ''}${safe}</div>`,
    iconSize: [0, 0],
  });
}
