// Owner-only user management (FR-R3): invite a staff member or another owner
// by email. Role changes and deactivation are plain profile updates, which
// RLS already limits to the owner.
import { corsHeaders, json, serviceClient } from '../_shared/http.ts';

Deno.serve(async (req) => {
  if (req.method === 'OPTIONS') return new Response('ok', { headers: corsHeaders });
  if (req.method !== 'POST') return json({ error: 'POST only' }, 405);

  const db = serviceClient();
  const jwt = (req.headers.get('Authorization') ?? '').replace(/^Bearer\s+/i, '');
  const { data: caller } = await db.auth.getUser(jwt);
  if (!caller?.user) return json({ error: 'Not signed in' }, 401);
  const { data: profile } = await db.from('profiles').select('role, active').eq('id', caller.user.id).maybeSingle();
  if (profile?.role !== 'owner' || !profile.active) return json({ error: 'Only the owner can invite users' }, 403);

  let body: { email?: string; full_name?: string; role?: string; phone?: string | null };
  try { body = await req.json(); } catch { return json({ error: 'Invalid JSON' }, 400); }
  const email = String(body.email ?? '').trim().toLowerCase();
  const role = body.role === 'owner' ? 'owner' : 'staff';
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return json({ error: 'A valid email is required' }, 400);
  if (body.phone && !/^\+254[17]\d{8}$/.test(body.phone)) return json({ error: 'Phone must look like +2547XXXXXXXX' }, 400);

  const { data: invited, error } = await db.auth.admin.inviteUserByEmail(email, {
    data: { full_name: body.full_name ?? '' },
    redirectTo: Deno.env.get('APP_ORIGIN') ?? undefined,
  });
  if (error || !invited.user) return json({ error: error?.message ?? 'Invite failed' }, 400);

  // The profile row was created by the auth trigger as staff; set the real role.
  await db.auth.admin.updateUserById(invited.user.id, { app_metadata: { role } });
  const { error: pErr } = await db.from('profiles')
    .update({ role, full_name: body.full_name ?? '', phone: body.phone || null })
    .eq('id', invited.user.id);
  if (pErr) return json({ error: pErr.message }, 400);
  return json({ id: invited.user.id, email, role });
});
