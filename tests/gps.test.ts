import { describe, expect, test, vi } from 'vitest';
import { md5 } from '../supabase/functions/_shared/gps/md5.ts';
import {
  parseTrackRecord, protrackLatest, protrackLogin, protrackSignature, tokenIsUsable,
} from '../supabase/functions/_shared/gps/protrack.ts';
import { hmacHex, parseStandardPayload, verifySignature } from '../supabase/functions/_shared/gps/webhook.ts';

describe('md5', () => {
  test('RFC 1321 vectors', () => {
    expect(md5('')).toBe('d41d8cd98f00b204e9800998ecf8427e');
    expect(md5('abc')).toBe('900150983cd24fb0d6963f7d28e17f72');
    expect(md5('The quick brown fox jumps over the lazy dog')).toBe('9e107d9d372bb6826bd81d3542a419d6');
    expect(md5('a'.repeat(1000))).toBe('cabe45dcc9ae5b66ba86600cca6b8ba8');
  });
});

describe('Protrack', () => {
  const cfg = { baseUrl: 'https://api.protrack365.com', account: 'fleet', password: 'Abc@34590' };

  test('signature matches the example in the Protrack documentation', () => {
    expect(protrackSignature('Abc@34590', 1556243443)).toBe('3844afd2c3bf68f0f3f4aa0a9ee8ee6c');
  });

  test('login builds the documented request and reads the token', async () => {
    const fetchFn = vi.fn(async () =>
      new Response(JSON.stringify({ code: 0, record: { access_token: 'tok', expires_in: 7200 } })));
    const token = await protrackLogin(cfg, fetchFn, 1556243443);
    const url = new URL(String((fetchFn.mock.calls[0] as unknown[])[0]));
    expect(url.pathname).toBe('/api/authorization');
    expect(url.searchParams.get('signature')).toBe('3844afd2c3bf68f0f3f4aa0a9ee8ee6c');
    expect(token).toEqual({ accessToken: 'tok', expiresAt: 1556243443 + 7200 });
    expect(tokenIsUsable(token, 1556243443 + 7200 - 301)).toBe(true);
    expect(tokenIsUsable(token, 1556243443 + 7200 - 299)).toBe(false);
  });

  test('errors carry the Protrack code', async () => {
    const fetchFn = async () => new Response(JSON.stringify({ code: 20001, message: 'Account or password error' }));
    await expect(protrackLogin(cfg, fetchFn, 1)).rejects.toMatchObject({ code: 20001 });
  });

  test('track records are parsed and bad ones skipped', () => {
    const p = parseTrackRecord({
      imei: '868120000000001', gpstime: 1764950000, latitude: -1.2921, longitude: 36.8219,
      speed: 42, course: 90, accstatus: 1, datastatus: 2,
    });
    expect(p).toEqual({
      provider: 'protrack', deviceId: '868120000000001', lat: -1.2921, lon: 36.8219,
      recordedAt: new Date(1764950000 * 1000), speedKph: 42, course: 90, ignition: true,
    });
    expect(parseTrackRecord({ imei: '1', gpstime: 1764950000, latitude: 0, longitude: 0 })).toBeNull();
    expect(parseTrackRecord({ imei: '1', gpstime: 0, latitude: -1, longitude: 36 })).toBeNull();
    expect(parseTrackRecord({ imei: '1', gpstime: 1764950000, latitude: -1, longitude: 36, datastatus: 1 })).toBeNull();
    expect(parseTrackRecord({ imei: '1', gpstime: 1764950000, latitude: -1, longitude: 36, accstatus: -1 })?.ignition).toBeNull();
  });

  test('latest positions are fetched 100 IMEIs at a time', async () => {
    const imeis = Array.from({ length: 150 }, (_, i) => `IMEI${i}`);
    const fetchFn = vi.fn(async (u: string | URL) => {
      const list = new URL(String(u)).searchParams.get('imeis')!.split(',');
      return new Response(JSON.stringify({
        code: 0,
        record: list.map((imei) => ({ imei, gpstime: 1764950000, latitude: -1.3, longitude: 36.8, datastatus: 2 })),
      }));
    });
    const out = await protrackLatest(cfg, { accessToken: 't', expiresAt: 0 }, imeis, fetchFn);
    expect(fetchFn).toHaveBeenCalledTimes(2);
    expect(out).toHaveLength(150);
  });
});

describe('signed webhook', () => {
  test('accepts a correct signature only', async () => {
    const body = JSON.stringify({ positions: [] });
    const sig = await hmacHex(body, 'secret-1234567890');
    expect(await verifySignature(body, sig, 'secret-1234567890')).toBe(true);
    expect(await verifySignature(body + ' ', sig, 'secret-1234567890')).toBe(false);
    expect(await verifySignature(body, null, 'secret-1234567890')).toBe(false);
    expect(await verifySignature(body, sig, '')).toBe(false);
  });

  test('validates the payload', () => {
    const ok = parseStandardPayload({
      positions: [{ provider: 'gpsgo', device_id: 'A1', lat: -1.29, lon: 36.82, recorded_at: '2026-12-05T10:00:00Z' }],
    });
    expect(ok[0]).toMatchObject({ provider: 'gpsgo', deviceId: 'A1', speedKph: null });
    expect(() => parseStandardPayload({ positions: [{ provider: 'x' }] })).toThrow(/provider/);
    expect(() => parseStandardPayload({})).toThrow(/positions/);
  });
});
