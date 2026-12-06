// Sends queued notifications (called by pg_cron every minute, and straight
// after a breach by gps-ingest). Also receives Africa's Talking delivery
// reports at  POST /functions/v1/notify?dlr=<AT_DLR_SECRET>  (FR-N3).
import { isCronCall, json, serviceClient } from '../_shared/http.ts';
import { processNotifications } from '../_shared/notify.ts';
import { timingSafeEqual } from '../_shared/gps/webhook.ts';

Deno.serve(async (req) => {
  if (req.method !== 'POST') return json({ error: 'POST only' }, 405);
  const db = serviceClient();
  const url = new URL(req.url);

  const dlr = url.searchParams.get('dlr');
  if (dlr !== null) {
    const secret = Deno.env.get('AT_DLR_SECRET') ?? '';
    if (secret.length < 16 || !timingSafeEqual(dlr, secret)) return json({ error: 'Forbidden' }, 403);
    const form = await req.formData();
    const id = String(form.get('id') ?? '');
    const status = String(form.get('status') ?? '');
    if (!id) return json({ error: 'Missing id' }, 400);
    const mapped = status === 'Success' ? 'delivered' : ['Failed', 'Rejected'].includes(status) ? 'failed' : null;
    if (mapped) {
      await db.from('notifications')
        .update({ status: mapped, last_error: mapped === 'failed' ? `Delivery report: ${form.get('failureReason') ?? status}` : null })
        .eq('provider_message_id', id);
    }
    return json({ ok: true });
  }

  if (!isCronCall(req)) return json({ error: 'Forbidden' }, 403);
  return json(await processNotifications(db));
});
