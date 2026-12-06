import { useEffect, useState, type FormEvent } from 'react';
import { Badge, Button, Card, Dialog, ErrorText, Field, Input, Notice, PageHeader, Select, Textarea } from '../components/ui';
import { useAuth } from '../lib/auth';
import { normaliseKenyanPhone } from '../lib/format';
import { currentSubscription, disablePush, enablePush, pushSupport } from '../lib/push';
import { friendlyError, supabase } from '../lib/supabase';
import type { Profile, Role } from '../lib/types';
import { useData } from '../lib/useData';

export function SettingsPage() {
  return (
    <>
      <PageHeader title="Settings" />
      <div className="grid gap-4 lg:grid-cols-2">
        <AlertsOnThisDevice />
        <Users />
        <Templates />
        <General />
      </div>
    </>
  );
}

function AlertsOnThisDevice() {
  const { profile } = useAuth();
  const [enabled, setEnabled] = useState(false);
  const [error, setError] = useState('');
  const [phone, setPhone] = useState(profile?.phone ?? '');
  const [phoneSaved, setPhoneSaved] = useState('');
  const support = pushSupport();

  useEffect(() => {
    currentSubscription().then((s) => setEnabled(!!s));
  }, []);

  const toggle = async () => {
    setError('');
    try {
      if (enabled) await disablePush();
      else await enablePush();
      setEnabled(!enabled);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const savePhone = async (e: FormEvent) => {
    e.preventDefault();
    const p = phone.trim() ? normaliseKenyanPhone(phone) : null;
    if (phone.trim() && !p) return setError('Enter a Kenyan mobile number.');
    const { error } = await supabase.from('profiles').update({ phone: p }).eq('id', profile!.id);
    if (error) return setError(friendlyError(error));
    setPhoneSaved('Saved.');
  };

  return (
    <Card title="My alerts">
      <div className="space-y-3 text-sm">
        <p>Boundary alerts come to this device as push notifications. If push fails, or no device is set up, they come by SMS to your phone.</p>
        {support === 'ios-not-installed' && <Notice tone="warn">On iPhone, add this app to your Home Screen first (Share, then Add to Home Screen), then open it from there.</Notice>}
        {support === 'no-key' && <Notice tone="warn">Push is not configured yet (VITE_VAPID_PUBLIC_KEY). SMS alerts still work.</Notice>}
        {support === 'unsupported' && <Notice tone="warn">This browser cannot receive push notifications. SMS alerts still work.</Notice>}
        {support === 'ok' && (
          <Button variant={enabled ? 'secondary' : 'primary'} onClick={toggle}>
            {enabled ? 'Turn off alerts on this device' : 'Turn on alerts on this device'}
          </Button>
        )}
        <form onSubmit={savePhone} className="flex items-end gap-2">
          <Field label="My phone for SMS alerts"><Input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="0712 345 678" /></Field>
          <Button type="submit" variant="secondary">Save</Button>
        </form>
        {phoneSaved && <p className="text-emerald-700">{phoneSaved}</p>}
        {!profile?.phone && !enabled && <Notice tone="warn">With no push device and no phone, you will not receive boundary alerts.</Notice>}
        <ErrorText>{error}</ErrorText>
      </div>
    </Card>
  );
}

function Users() {
  const { profile: me } = useAuth();
  const { data, error, reload } = useData(() => supabase.from('profiles').select('*').order('created_at'));
  const [inviting, setInviting] = useState(false);
  const [actionError, setActionError] = useState('');

  const update = async (id: string, patch: Partial<Profile>) => {
    setActionError('');
    const { error } = await supabase.from('profiles').update(patch).eq('id', id);
    if (error) setActionError(/active owner/.test(error.message) ? 'There must always be at least one active owner.' : friendlyError(error));
    reload();
  };

  return (
    <Card title="People" actions={<Button variant="secondary" onClick={() => setInviting(true)}>Invite</Button>}>
      <ErrorText>{error || actionError}</ErrorText>
      <ul className="divide-y divide-slate-100 text-sm">
        {((data ?? []) as Profile[]).map((p) => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
            <div>
              <div className="font-medium">{p.full_name || 'No name'} {p.id === me?.id && <span className="text-slate-500">(you)</span>}</div>
              <div className="text-slate-500">{p.phone ?? 'No phone'}</div>
            </div>
            <div className="flex items-center gap-2">
              {!p.active && <Badge tone="amber">Disabled</Badge>}
              <Select value={p.role} onChange={(e) => update(p.id, { role: e.target.value as Role })} className="w-28">
                <option value="staff">Staff</option>
                <option value="owner">Owner</option>
              </Select>
              <Button variant="ghost" onClick={() => update(p.id, { active: !p.active })}>{p.active ? 'Disable' : 'Enable'}</Button>
            </div>
          </li>
        ))}
      </ul>
      <Dialog open={inviting} title="Invite someone" onClose={() => setInviting(false)}>
        <InviteForm onDone={() => { setInviting(false); reload(); }} />
      </Dialog>
    </Card>
  );
}

function InviteForm({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ email: '', full_name: '', role: 'staff', phone: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const phone = form.phone.trim() ? normaliseKenyanPhone(form.phone) : null;
    if (form.phone.trim() && !phone) return setError('Enter a Kenyan mobile number.');
    setBusy(true);
    const { data, error } = await supabase.functions.invoke('admin-users', { body: { ...form, phone } });
    setBusy(false);
    if (error || data?.error) return setError(data?.error ?? error?.message ?? 'Invite failed');
    onDone();
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label="Email"><Input type="email" required value={form.email} onChange={set('email')} /></Field>
      <Field label="Name"><Input value={form.full_name} onChange={set('full_name')} /></Field>
      <Field label="Phone (optional)"><Input type="tel" value={form.phone} onChange={set('phone')} /></Field>
      <Field label="Role" hint="Staff can manage clients, hires and payments. Owners can do everything, including the map.">
        <Select value={form.role} onChange={set('role')}>
          <option value="staff">Staff</option>
          <option value="owner">Owner</option>
        </Select>
      </Field>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" disabled={busy} className="w-full">{busy ? 'Sending…' : 'Send invite'}</Button>
    </form>
  );
}

function Templates() {
  const { data, error, reload } = useData(() => supabase.from('message_templates').select('*').order('key'));
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState('');

  const save = async (key: string) => {
    const { error } = await supabase.from('message_templates').update({ body: drafts[key] }).eq('key', key);
    setMsg(error ? friendlyError(error) : 'Saved.');
    reload();
  };

  return (
    <Card title="Alert messages">
      <p className="mb-3 text-sm text-slate-600">
        Placeholders: {'{{plate}} {{time}} {{client_name}} {{client_phone}} {{company_name}}'}. Keep SMS under 160 characters to send as one message.
      </p>
      <ErrorText>{error}</ErrorText>
      <div className="space-y-4">
        {((data ?? []) as { key: string; description: string; body: string }[]).map((t) => {
          const value = drafts[t.key] ?? t.body;
          return (
            <div key={t.key}>
              <Field label={t.description} hint={`${value.length} characters`}>
                <Textarea value={value} onChange={(e) => setDrafts({ ...drafts, [t.key]: e.target.value })} />
              </Field>
              <Button variant="secondary" className="mt-2" disabled={value === t.body} onClick={() => save(t.key)}>Save</Button>
            </div>
          );
        })}
      </div>
      {msg && <p className="mt-2 text-sm text-slate-600">{msg}</p>}
    </Card>
  );
}

interface AppSettings {
  company_name: string;
  stale_after_minutes: number;
  location_retention_days: number;
  breach_min_points: number;
  breach_min_seconds: number;
  return_grace_minutes: number;
}

function General() {
  const { data, error } = useData(() => supabase.from('app_settings').select('*').maybeSingle());
  const [form, setForm] = useState<AppSettings | null>(null);
  const [msg, setMsg] = useState('');
  useEffect(() => { if (data) setForm(data as AppSettings); }, [data]);
  if (!form) return <Card title="General"><ErrorText>{error}</ErrorText></Card>;

  const num = (k: keyof AppSettings) => (e: { target: { value: string } }) => setForm({ ...form, [k]: Number(e.target.value) });
  const save = async (e: FormEvent) => {
    e.preventDefault();
    const { error } = await supabase.from('app_settings').update(form).eq('id', true);
    setMsg(error ? friendlyError(error) : 'Saved.');
  };

  return (
    <Card title="General">
      <form onSubmit={save} className="grid gap-3 sm:grid-cols-2">
        <Field label="Company name (used in SMS)">
          <Input value={form.company_name} onChange={(e) => setForm({ ...form, company_name: e.target.value })} />
        </Field>
        <Field label="Grace at final return (minutes)"><Input type="number" min={0} value={form.return_grace_minutes} onChange={num('return_grace_minutes')} /></Field>
        <Field label="Tracker counts as stale after (minutes)"><Input type="number" min={1} value={form.stale_after_minutes} onChange={num('stale_after_minutes')} /></Field>
        <Field label="Keep location history (days)"><Input type="number" min={7} value={form.location_retention_days} onChange={num('location_retention_days')} /></Field>
        <Field label="Breach needs this many points outside"><Input type="number" min={1} value={form.breach_min_points} onChange={num('breach_min_points')} /></Field>
        <Field label="…and this many seconds outside"><Input type="number" min={0} value={form.breach_min_seconds} onChange={num('breach_min_seconds')} /></Field>
        <div className="sm:col-span-2">
          <Button type="submit">Save</Button>
          {msg && <span className="ml-3 text-sm text-slate-600">{msg}</span>}
        </div>
      </form>
    </Card>
  );
}
