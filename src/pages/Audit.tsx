import { useMemo, useState } from 'react';
import { Badge, Button, Card, Empty, ErrorText, Field, Input, Loading, PageHeader, Select } from '../components/ui';
import { formatNairobi, fromNairobiLocalInput } from '../lib/format';
import { supabase } from '../lib/supabase';
import type { AuditRow, Profile } from '../lib/types';
import { useData } from '../lib/useData';

const ENTITIES = [
  'payments', 'hires', 'vehicles', 'vehicle_rates', 'clients', 'breaches',
  'notifications', 'geofences', 'profiles', 'app_settings', 'message_templates',
];
const PAGE = 50;
const SKIP_KEYS = new Set(['updated_at']);

function changedKeys(r: AuditRow): string[] {
  if (r.action !== 'update' || !r.before || !r.after) return [];
  return Object.keys(r.after).filter((k) => !SKIP_KEYS.has(k) && JSON.stringify(r.before![k]) !== JSON.stringify(r.after![k]));
}

function short(v: unknown): string {
  if (v === null || v === undefined) return '—';
  const s = typeof v === 'string' ? v : JSON.stringify(v);
  return s.length > 60 ? `${s.slice(0, 57)}…` : s;
}

export function AuditPage() {
  const [entity, setEntity] = useState('');
  const [actor, setActor] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<number | null>(null);

  const people = useData(() => supabase.from('profiles').select('id, full_name, role'));
  const names = useMemo(() => new Map(((people.data ?? []) as Profile[]).map((p) => [p.id, p.full_name || p.role])), [people.data]);

  const { data, error, loading } = useData(() => {
    let q = supabase.from('audit_log').select('*').order('at', { ascending: false }).range(page * PAGE, page * PAGE + PAGE - 1);
    if (entity) q = q.eq('entity', entity);
    if (actor === 'system') q = q.eq('actor_kind', 'system');
    else if (actor) q = q.eq('actor_id', actor);
    if (from) q = q.gte('at', fromNairobiLocalInput(`${from}T00:00`).toISOString());
    if (to) q = q.lt('at', new Date(fromNairobiLocalInput(`${to}T00:00`).getTime() + 86_400_000).toISOString());
    return q;
  }, [entity, actor, from, to, page]);

  const rows = (data ?? []) as AuditRow[];
  const resetPage = <T,>(fn: (v: T) => void) => (v: T) => { fn(v); setPage(0); };

  return (
    <>
      <PageHeader title="Audit log" subtitle="Every change, who made it and when. Entries can never be edited or deleted." />
      <Card className="mb-4">
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="What">
            <Select value={entity} onChange={(e) => resetPage(setEntity)(e.target.value)}>
              <option value="">Everything</option>
              {ENTITIES.map((e) => <option key={e} value={e}>{e.replace(/_/g, ' ')}</option>)}
            </Select>
          </Field>
          <Field label="Who">
            <Select value={actor} onChange={(e) => resetPage(setActor)(e.target.value)}>
              <option value="">Anyone</option>
              <option value="system">System</option>
              {((people.data ?? []) as Profile[]).map((p) => <option key={p.id} value={p.id}>{p.full_name || p.id.slice(0, 8)}</option>)}
            </Select>
          </Field>
          <Field label="From"><Input type="date" value={from} onChange={(e) => resetPage(setFrom)(e.target.value)} /></Field>
          <Field label="To"><Input type="date" value={to} onChange={(e) => resetPage(setTo)(e.target.value)} /></Field>
        </div>
      </Card>
      <ErrorText>{error}</ErrorText>
      <Card>
        {loading && !data ? <Loading /> : rows.length === 0 ? <Empty>No entries match.</Empty> : (
          <ul className="divide-y divide-slate-100">
            {rows.map((r) => {
              const keys = changedKeys(r);
              return (
                <li key={r.id} className="py-2.5 text-sm">
                  <button className="flex w-full flex-wrap items-center justify-between gap-2 text-left" onClick={() => setOpen(open === r.id ? null : r.id)}>
                    <span>
                      <Badge tone={r.action === 'insert' ? 'green' : r.action === 'delete' ? 'red' : 'sky'}>{r.action}</Badge>{' '}
                      <span className="font-medium">{r.entity.replace(/_/g, ' ')}</span>
                      {keys.length > 0 && <span className="text-slate-500"> · {keys.join(', ')}</span>}
                    </span>
                    <span className="text-slate-500">
                      {r.actor_kind === 'system' ? 'System' : names.get(r.actor_id ?? '') ?? 'Unknown user'} · {formatNairobi(r.at)}
                    </span>
                  </button>
                  {open === r.id && (
                    <div className="mt-2 overflow-x-auto rounded-lg bg-slate-50 p-3 font-mono text-xs">
                      {r.action === 'update' ? (
                        keys.map((k) => <div key={k}>{k}: {short(r.before?.[k])} → {short(r.after?.[k])}</div>)
                      ) : (
                        <pre className="whitespace-pre-wrap">{JSON.stringify(r.after ?? r.before, null, 2)}</pre>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <div className="mt-3 flex justify-between">
          <Button variant="secondary" disabled={page === 0} onClick={() => setPage(page - 1)}>Newer</Button>
          <Button variant="secondary" disabled={rows.length < PAGE} onClick={() => setPage(page + 1)}>Older</Button>
        </div>
      </Card>
    </>
  );
}
