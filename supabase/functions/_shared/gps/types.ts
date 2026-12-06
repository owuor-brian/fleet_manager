// Standard position record. Every tracker adapter converts its provider's
// format into this shape (FR-G0); nothing else in the app sees provider data.

export type GpsProvider = 'protrack' | 'gpsgo';

export interface PositionRecord {
  provider: GpsProvider;
  deviceId: string;
  lat: number;
  lon: number;
  recordedAt: Date;
  speedKph: number | null;
  course: number | null;
  ignition: boolean | null;
}

export type Fetcher = (input: string | URL, init?: RequestInit) => Promise<Response>;

/** Arguments for public.ingest_position(). */
export function toIngestArgs(p: PositionRecord) {
  return {
    p_provider: p.provider,
    p_device_id: p.deviceId,
    p_lat: p.lat,
    p_lon: p.lon,
    p_recorded_at: p.recordedAt.toISOString(),
    p_speed_kph: p.speedKph,
    p_course: p.course,
    p_ignition: p.ignition,
  };
}
