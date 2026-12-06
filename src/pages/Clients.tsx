import { useMemo, useState, type FormEvent } from 'react';
import { Button, Card, Dialog, Empty, ErrorText, Field, Input, Loading, PageHeader, Textarea } from '../components/ui';
import { normaliseKenyanPhone } from '../lib/format';
import { friendlyError, supabase } from '../lib/supabase';
import type { Client } from '../lib/types';
import { useData } from '../lib/useData';

export function ClientsPage() {
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState<Client | 'new' | null>(null);
  const { data, error, loading, reload } = useData(() => supabase.from('clients').select('*').order('full_name'));

  const list = useMemo(() => {
    const term = search.trim().toLowerCase();
    const all = (data ?? []) as Client[];
    return term ? all.filter((c) => `${c.full_name} ${c.phone} ${c.national_id ?? ''} ${c.licence_number ?? ''}`.toLowerCase().includes(term)) : all;
  }, [data, search]);

  return (
    <>
      <PageHeader title="Clients" actions={<Button onClick={() => setEditing('new')}>Add client</Button>} />
      <Input placeholder="Search name, phone, ID or licence" value={search} onChange={(e) => setSearch(e.target.value)} className="mb-3" />
      <ErrorText>{error}</ErrorText>
      <Card>
        {loading && !data ? <Loading /> : list.length === 0 ? <Empty>No clients found.</Empty> : (
          <ul className="divide-y divide-slate-100">
            {list.map((c) => (
              <li key={c.id} className="flex items-center justify-between gap-3 py-3">
                <div>
                  <div className="font-medium">{c.full_name}</div>
                  <div className="text-sm text-slate-600">
                    <a href={`tel:${c.phone}`} className="underline">{c.phone}</a>
                    {c.national_id && ` · ID ${c.national_id}`}
                    {c.licence_number && ` · DL ${c.licence_number}`}
                  </div>
                </div>
                <Button variant="ghost" onClick={() => setEditing(c)}>Edit</Button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Dialog open={editing !== null} title={editing === 'new' ? 'Add client' : 'Edit client'} onClose={() => setEditing(null)}>
        {editing !== null && (
          <ClientForm client={editing === 'new' ? null : editing} onSaved={() => { setEditing(null); reload(); }} />
        )}
      </Dialog>
    </>
  );
}

export function ClientForm({ client, onSaved }: { client?: Client | null; onSaved: (c: Client) => void }) {
  const [form, setForm] = useState({
    full_name: client?.full_name ?? '',
    phone: client?.phone ?? '',
    national_id: client?.national_id ?? '',
    licence_number: client?.licence_number ?? '',
    notes: client?.notes ?? '',
  });
  const [error, setError] = useState('');
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const phone = normaliseKenyanPhone(form.phone);
    if (!phone) return setError('Enter a Kenyan mobile number, e.g. 0712 345 678. It is needed for boundary warnings.');
    const row = {
      full_name: form.full_name.trim(),
      phone,
      national_id: form.national_id.trim() || null,
      licence_number: form.licence_number.trim() || null,
      notes: form.notes.trim() || null,
    };
    const res = client
      ? await supabase.from('clients').update(row).eq('id', client.id).select().single()
      : await supabase.from('clients').insert(row).select().single();
    if (res.error) return setError(friendlyError(res.error));
    onSaved(res.data as Client);
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label="Full name"><Input required value={form.full_name} onChange={set('full_name')} /></Field>
      <Field label="Mobile number" hint="Boundary warnings are sent here by SMS.">
        <Input required type="tel" value={form.phone} onChange={set('phone')} placeholder="0712 345 678" />
      </Field>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="National ID"><Input value={form.national_id} onChange={set('national_id')} /></Field>
        <Field label="Driving licence"><Input value={form.licence_number} onChange={set('licence_number')} /></Field>
      </div>
      <Field label="Notes"><Textarea value={form.notes} onChange={set('notes')} /></Field>
      <p className="text-xs text-slate-500">Tell the client that the vehicle is tracked by GPS while on hire.</p>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" className="w-full">Save client</Button>
    </form>
  );
}
