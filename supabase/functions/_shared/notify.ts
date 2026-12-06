// Sends queued notifications (FR-N1 to FR-N3): web push to owners, SMS via
// Africa's Talking to owners (fallback) and clients. Each row is claimed
// before sending so two runs never send the same message twice.
import type { SupabaseClient } from 'npm:@supabase/supabase-js@2';
import webpush from 'npm:web-push@3.6.7';

const MAX_ATTEMPTS = 3;

class PermanentError extends Error {}

interface NotificationRow {
  id: string;
  breach_id: string | null;
  kind: 'breach_owner' | 'breach_client';
  channel: 'push' | 'sms';
  recipient: string;
  body: string;
  attempts: number;
}

export async function sendSms(to: string, message: string): Promise<string> {
  const username = Deno.env.get('AT_USERNAME');
  const apiKey = Deno.env.get('AT_API_KEY');
  if (!username || !apiKey) throw new PermanentError('SMS is not configured (AT_USERNAME, AT_API_KEY)');
  const base = username === 'sandbox' ? 'https://api.sandbox.africastalking.com' : 'https://api.africastalking.com';
  const form = new URLSearchParams({ username, to, message });
  const senderId = Deno.env.get('AT_SENDER_ID');
  if (senderId) form.set('from', senderId);
  const res = await fetch(`${base}/version1/messaging`, {
    method: 'POST',
    headers: { apiKey, Accept: 'application/json', 'Content-Type': 'application/x-www-form-urlencoded' },
    body: form,
  });
  if (!res.ok) throw new Error(`Africa's Talking HTTP ${res.status}: ${await res.text()}`);
  const json = await res.json();
  const r = json?.SMSMessageData?.Recipients?.[0];
  if (!r || r.status !== 'Success') {
    const reason = r?.status ?? json?.SMSMessageData?.Message ?? 'unknown';
    // Invalid numbers and blacklisted recipients will not succeed on retry.
    if (/Invalid|Blacklist|Rejected/i.test(reason)) throw new PermanentError(`SMS rejected: ${reason}`);
    throw new Error(`SMS failed: ${reason}`);
  }
  return String(r.messageId);
}

let vapidReady = false;
function setupVapid() {
  if (vapidReady) return;
  const pub = Deno.env.get('VAPID_PUBLIC_KEY');
  const priv = Deno.env.get('VAPID_PRIVATE_KEY');
  if (!pub || !priv) throw new PermanentError('Web push is not configured (VAPID keys)');
  webpush.setVapidDetails(Deno.env.get('VAPID_SUBJECT') ?? 'mailto:owner@example.com', pub, priv);
  vapidReady = true;
}

async function sendPush(db: SupabaseClient, n: NotificationRow): Promise<{ userId: string | null }> {
  const { data: sub } = await db.from('push_subscriptions').select('*').eq('id', n.recipient).maybeSingle();
  if (!sub) throw Object.assign(new PermanentError('Push subscription no longer exists'), { userId: null });
  try {
    setupVapid();
    await webpush.sendNotification(
      { endpoint: sub.endpoint, keys: { p256dh: sub.p256dh, auth: sub.auth } },
      JSON.stringify({ title: 'Geofence alert', body: n.body, url: '/map', tag: n.breach_id }),
      { TTL: 3600, urgency: 'high' },
    );
    return { userId: sub.user_id };
  } catch (e: any) {
    const err = e instanceof PermanentError ? e : new Error(String(e?.body ?? e?.message ?? e));
    if (e?.statusCode === 404 || e?.statusCode === 410) {
      // The browser dropped this subscription; remove it and fall back to SMS.
      await db.from('push_subscriptions').delete().eq('id', sub.id);
      throw Object.assign(new PermanentError('Push subscription expired'), { userId: sub.user_id });
    }
    throw Object.assign(err, { userId: sub.user_id });
  }
}

/** Owner alert by push failed for good: send it by SMS instead (FR-N1). */
async function fallbackToSms(db: SupabaseClient, n: NotificationRow, userId: string | null) {
  let q = db.from('profiles').select('phone').eq('role', 'owner').eq('active', true).not('phone', 'is', null);
  if (userId) q = q.eq('id', userId);
  const { data: owners } = await q;
  for (const o of owners ?? []) {
    await db.from('notifications').upsert(
      { breach_id: n.breach_id, kind: n.kind, channel: 'sms', recipient: o.phone, body: n.body },
      { onConflict: 'breach_id,kind,channel,recipient', ignoreDuplicates: true },
    );
  }
}

export async function processNotifications(
  db: SupabaseClient,
  limit = 50,
  isFollowUp = false,
): Promise<{ sent: number; failed: number; retry: number }> {
  const result = { sent: 0, failed: 0, retry: 0 };
  const { data: pending, error } = await db
    .from('notifications')
    .select('id, breach_id, kind, channel, recipient, body, attempts')
    .eq('status', 'pending')
    .order('created_at')
    .limit(limit);
  if (error) throw error;

  for (const n of (pending ?? []) as NotificationRow[]) {
    const { data: claimed } = await db
      .from('notifications')
      .update({ status: 'sending', attempts: n.attempts + 1 })
      .eq('id', n.id)
      .eq('status', 'pending')
      .select('id')
      .maybeSingle();
    if (!claimed) continue;

    try {
      let providerId: string | null = null;
      if (n.channel === 'sms') providerId = await sendSms(n.recipient, n.body);
      else await sendPush(db, n);
      await db.from('notifications')
        .update({ status: 'sent', sent_at: new Date().toISOString(), provider_message_id: providerId, last_error: null })
        .eq('id', n.id);
      result.sent++;
    } catch (e: any) {
      const final = e instanceof PermanentError || n.attempts + 1 >= MAX_ATTEMPTS;
      await db.from('notifications')
        .update({ status: final ? 'failed' : 'pending', last_error: String(e?.message ?? e).slice(0, 500) })
        .eq('id', n.id);
      if (final) {
        result.failed++;
        if (n.channel === 'push' && n.kind === 'breach_owner') await fallbackToSms(db, n, e?.userId ?? null);
      } else {
        result.retry++;
      }
    }
  }
  // Fallback SMS rows created above are sent on this same run.
  if (result.failed > 0 && !isFollowUp) {
    const again = await processNotifications(db, 20, true);
    result.sent += again.sent;
    result.failed += again.failed;
    result.retry += again.retry;
  }
  return result;
}
