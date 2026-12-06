// GPS intake (FR-G1 to FR-G4).
//  - pg_cron calls it every 30 s with {"mode":"poll"} and the CRON_SECRET
//    header: it polls Protrack for every Protrack vehicle.
//  - Webhooks (simulator today, gps-go.com later if it can push) POST the
//    standard format with an HMAC x-signature header.
// Every point goes through public.ingest_position(), which stores it,
// updates the live marker and runs the geofence check.
import type { SupabaseClient } from 'npm:@supabase/supabase-js@2';
import { isCronCall, json, serviceClient } from '../_shared/http.ts';
import { processNotifications } from '../_shared/notify.ts';
import { toIngestArgs, type PositionRecord } from '../_shared/gps/types.ts';
import { parseStandardPayload, verifySignature } from '../_shared/gps/webhook.ts';
import {
  PROTRACK_TOKEN_ERRORS, ProtrackError, protrackLatest, protrackLogin, tokenIsUsable,
  type ProtrackConfig, type ProtrackToken,
} from '../_shared/gps/protrack.ts';

const TOKEN_KEY = 'protrack_token';

function protrackConfig(): ProtrackConfig | null {
  const account = Deno.env.get('PROTRACK_ACCOUNT');
  const password = Deno.env.get('PROTRACK_PASSWORD');
  if (!account || !password) return null;
  return { account, password, baseUrl: Deno.env.get('PROTRACK_BASE_URL') ?? 'https://api.protrack365.com' };
}

async function loadToken(db: SupabaseClient): Promise<ProtrackToken | null> {
  const { data } = await db.from('integration_state').select('value').eq('key', TOKEN_KEY).maybeSingle();
  return (data?.value as ProtrackToken) ?? null;
}

async function freshToken(db: SupabaseClient, cfg: ProtrackConfig): Promise<ProtrackToken> {
  const token = await protrackLogin(cfg, fetch, Math.floor(Date.now() / 1000));
  await db.from('integration_state').upsert({ key: TOKEN_KEY, value: token, updated_at: new Date().toISOString() });
  return token;
}

async function pollProtrack(db: SupabaseClient): Promise<{ positions: PositionRecord[]; note?: string }> {
  const cfg = protrackConfig();
  if (!cfg) return { positions: [], note: 'Protrack not configured' };
  const { data: vehicles, error } = await db
    .from('vehicles').select('gps_device_id').eq('gps_provider', 'protrack').neq('status', 'archived');
  if (error) throw error;
  const imeis = (vehicles ?? []).map((v) => v.gps_device_id as string);
  if (imeis.length === 0) return { positions: [], note: 'No Protrack vehicles' };

  let token = await loadToken(db);
  if (!tokenIsUsable(token, Math.floor(Date.now() / 1000))) token = await freshToken(db, cfg);
  try {
    return { positions: await protrackLatest(cfg, token!, imeis, fetch) };
  } catch (e) {
    // A token can be invalidated early (for example by a login elsewhere). Retry once.
    if (e instanceof ProtrackError && PROTRACK_TOKEN_ERRORS.has(e.code)) {
      token = await freshToken(db, cfg);
      return { positions: await protrackLatest(cfg, token, imeis, fetch) };
    }
    throw e;
  }
}

async function ingestAll(db: SupabaseClient, positions: PositionRecord[]) {
  const outcomes: Record<string, number> = {};
  // Oldest first, so the live marker and geofence see points in order.
  for (const p of [...positions].sort((a, b) => a.recordedAt.getTime() - b.recordedAt.getTime())) {
    const { data, error } = await db.rpc('ingest_position', toIngestArgs(p));
    const key = error ? 'error' : String(data);
    if (error) console.error('ingest_position failed', p.deviceId, error.message);
    outcomes[key] = (outcomes[key] ?? 0) + 1;
  }
  return outcomes;
}

Deno.serve(async (req) => {
  if (req.method !== 'POST') return json({ error: 'POST only' }, 405);
  const db = serviceClient();
  const raw = await req.text();
  let positions: PositionRecord[];
  let note: string | undefined;

  if (isCronCall(req)) {
    let body: any = {};
    try { body = raw ? JSON.parse(raw) : {}; } catch { return json({ error: 'Invalid JSON' }, 400); }
    if (body.mode !== 'poll') return json({ error: 'Unknown mode' }, 400);
    try {
      ({ positions, note } = await pollProtrack(db));
    } catch (e) {
      console.error('Protrack poll failed', e);
      return json({ error: String((e as Error).message ?? e) }, 502);
    }
  } else {
    const ok = await verifySignature(raw, req.headers.get('x-signature'), Deno.env.get('GPS_WEBHOOK_SECRET') ?? '');
    if (!ok) return json({ error: 'Invalid signature' }, 401);
    try { positions = parseStandardPayload(JSON.parse(raw)); }
    catch (e) { return json({ error: (e as Error).message }, 400); }
  }

  const outcomes = await ingestAll(db, positions);
  let notifications;
  if (outcomes.breach_opened) notifications = await processNotifications(db);
  return json({ received: positions.length, outcomes, notifications, note });
});
