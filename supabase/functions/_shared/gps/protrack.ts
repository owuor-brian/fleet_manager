// Protrack open API adapter (https://www.protrack365.com/api.html).
// Pull-only: no webhooks, so positions are polled (FR-G1, FR-G4).
//   Login:  GET /api/authorization?time&account&signature
//           signature = md5(md5(password) + time); token lasts 2 h and a new
//           login invalidates the old token, so the token is cached.
//   Latest: GET /api/track?access_token&imeis  (max 100 IMEIs per call)

import { md5 } from './md5.ts';
import type { Fetcher, PositionRecord } from './types.ts';

export interface ProtrackConfig {
  baseUrl: string;
  account: string;
  password: string;
}

export interface ProtrackToken {
  accessToken: string;
  /** Unix seconds. */
  expiresAt: number;
}

export class ProtrackError extends Error {
  constructor(public code: number, message: string) {
    super(`Protrack error ${code}: ${message || 'no message'}`);
  }
}

/** Codes that mean "log in again". */
export const PROTRACK_TOKEN_ERRORS = new Set([10002, 10003, 10010, 10011, 10012]);
export const PROTRACK_MAX_IMEIS = 100;
/** Refresh this many seconds before the token expires. */
export const PROTRACK_REFRESH_MARGIN_S = 300;

export function protrackSignature(password: string, unixSeconds: number): string {
  return md5(md5(password) + String(unixSeconds));
}

export function tokenIsUsable(token: ProtrackToken | null | undefined, nowS: number): token is ProtrackToken {
  return !!token && token.expiresAt - PROTRACK_REFRESH_MARGIN_S > nowS;
}

async function call(fetchFn: Fetcher, url: URL): Promise<any> {
  const res = await fetchFn(url, { headers: { Accept: 'application/json' } });
  if (!res.ok) throw new ProtrackError(-1, `HTTP ${res.status}`);
  const json = await res.json();
  if (json?.code !== 0) throw new ProtrackError(Number(json?.code ?? -1), String(json?.message ?? ''));
  return json;
}

export async function protrackLogin(cfg: ProtrackConfig, fetchFn: Fetcher, nowS: number): Promise<ProtrackToken> {
  const url = new URL('/api/authorization', cfg.baseUrl);
  url.searchParams.set('time', String(nowS));
  url.searchParams.set('account', cfg.account);
  url.searchParams.set('signature', protrackSignature(cfg.password, nowS));
  const json = await call(fetchFn, url);
  const token = json?.record?.access_token;
  if (!token) throw new ProtrackError(-1, 'Login response had no access_token');
  return { accessToken: String(token), expiresAt: nowS + Number(json.record.expires_in ?? 7200) };
}

/** Protrack times are documented as UNIX timestamps; accept ms defensively. */
function toDate(t: unknown): Date | null {
  const n = Number(t);
  if (!Number.isFinite(n) || n <= 0) return null;
  return new Date(n > 1e12 ? n : n * 1000);
}

const num = (v: unknown): number | null => {
  const n = Number(v);
  return v === null || v === undefined || v === '' || !Number.isFinite(n) ? null : n;
};

export function parseTrackRecord(r: any): PositionRecord | null {
  if (!r || !r.imei) return null;
  // datastatus 1 = never online: no real position yet.
  if (Number(r.datastatus) === 1) return null;
  const recordedAt = toDate(r.gpstime);
  const lat = num(r.latitude);
  const lon = num(r.longitude);
  if (!recordedAt || lat === null || lon === null || (lat === 0 && lon === 0)) return null;
  const acc = Number(r.accstatus);
  return {
    provider: 'protrack',
    deviceId: String(r.imei),
    lat,
    lon,
    recordedAt,
    speedKph: num(r.speed),
    course: num(r.course),
    ignition: acc === 1 ? true : acc === 0 ? false : null,
  };
}

export async function protrackLatest(
  cfg: ProtrackConfig,
  token: ProtrackToken,
  imeis: string[],
  fetchFn: Fetcher,
): Promise<PositionRecord[]> {
  const out: PositionRecord[] = [];
  for (let i = 0; i < imeis.length; i += PROTRACK_MAX_IMEIS) {
    const url = new URL('/api/track', cfg.baseUrl);
    url.searchParams.set('access_token', token.accessToken);
    url.searchParams.set('imeis', imeis.slice(i, i + PROTRACK_MAX_IMEIS).join(','));
    const json = await call(fetchFn, url);
    for (const r of Array.isArray(json.record) ? json.record : []) {
      const p = parseTrackRecord(r);
      if (p) out.push(p);
    }
  }
  return out;
}
