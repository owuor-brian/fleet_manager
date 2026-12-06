// Signed webhook in the app's own standard format. Used by the GPS simulator
// today, and by gps-go.com later if it can push positions to a URL.
//   POST /functions/v1/gps-ingest
//   x-signature: hex(HMAC-SHA256(raw body, GPS_WEBHOOK_SECRET))
//   { "positions": [ { "provider", "device_id", "lat", "lon", "recorded_at",
//                      "speed_kph"?, "course"?, "ignition"? } ] }

import type { GpsProvider, PositionRecord } from './types.ts';

const enc = new TextEncoder();

export async function hmacHex(body: string, secret: string): Promise<string> {
  const key = await crypto.subtle.importKey('raw', enc.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(body));
  return Array.from(new Uint8Array(sig), (b) => b.toString(16).padStart(2, '0')).join('');
}

export function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export async function verifySignature(body: string, signature: string | null, secret: string): Promise<boolean> {
  if (!signature || !secret) return false;
  return timingSafeEqual(await hmacHex(body, secret), signature.trim().toLowerCase());
}

const PROVIDERS: GpsProvider[] = ['protrack', 'gpsgo'];

export function parseStandardPayload(json: unknown): PositionRecord[] {
  const list = (json as any)?.positions;
  if (!Array.isArray(list)) throw new Error('Body must be { positions: [...] }');
  if (list.length > 500) throw new Error('At most 500 positions per request');
  return list.map((p: any, i: number) => {
    const recordedAt = new Date(p?.recorded_at);
    if (!PROVIDERS.includes(p?.provider)) throw new Error(`positions[${i}].provider is invalid`);
    if (!p?.device_id) throw new Error(`positions[${i}].device_id is required`);
    if (!Number.isFinite(p?.lat) || !Number.isFinite(p?.lon)) throw new Error(`positions[${i}] lat/lon must be numbers`);
    if (Number.isNaN(recordedAt.getTime())) throw new Error(`positions[${i}].recorded_at is not a date`);
    return {
      provider: p.provider,
      deviceId: String(p.device_id),
      lat: p.lat,
      lon: p.lon,
      recordedAt,
      speedKph: Number.isFinite(p.speed_kph) ? p.speed_kph : null,
      course: Number.isFinite(p.course) ? p.course : null,
      ignition: typeof p.ignition === 'boolean' ? p.ignition : null,
    };
  });
}
