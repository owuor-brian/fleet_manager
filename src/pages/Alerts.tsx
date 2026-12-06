import { useEffect, useState } from 'react';
import { Badge, Button, Card, Dialog, Empty, ErrorText, Field, Loading, PageHeader, Textarea } from '../components/ui';
import { formatNairobi } from '../lib/format';
import { friendlyError, supabase } from '../lib/supabase';
import { useData } from '../lib/useData';

interface BreachRow {
  id: string;
  opened_at: string;
  closed_at: string | null;
  acknowledged_at: string | null;
  ack_note: string | null;
  exit_lat: number;
  exit_lon: number;
  vehicles: { plate: string; make: string; model: string } | null;
  hires: { clients: { full_name: string; phone: string } | null } | null;
  notifications: { kind: string; channel: string; status: string; last_error: string | null }[];
}

const STATUS_TONE: Record<string, 'green' | 'amber' | 'red' | 'slate'> = {
  delivered: 'green', sent: 'green', pending: 'amber', sending: 'amber', failed: 'red',
};

export function AlertsPage() {
  const [showAll, setShowAll] = useState(false);
  const [acking, setAcking] = useState<BreachRow | null>(null);
  const { data, error, loading, reload } = useData(() => {
    let q = supabase
      .from('breaches')
      .select('id, opened_at, closed_at, acknowledged_at, ack_note, exit_lat, exit_lon, vehicles(plate, make, model), hires(clients(full_name, phone)), notifications(kind, channel, status, last_error)')
      .order('opened_at', { ascending: false })
      .limit(100);
    if (!showAll) q = q.or('closed_at.is.null,acknowledged_at.is.null');
    return q;
  }, [showAll]);

  useEffect(() => {
    const ch = supabase
      .channel('alerts')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'breaches' }, () => reload())
      .subscribe();
    return () => { supabase.removeChannel(ch); };
  }, [reload]);

  const rows = (data ?? []) as unknown as BreachRow[];

  return (
    <>
      <PageHeader
        title="Boundary alerts"
        subtitle="A red badge stays until the vehicle is back inside and you acknowledge it."
        actions={
          <label className="flex items-center gap-2 text-sm text-slate-600">
            <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> Show history
          </label>
        }
      />
      <ErrorText>{error}</ErrorText>
      <Card>
        {loading && !data ? <Loading /> : rows.length === 0 ? <Empty>No boundary alerts.</Empty> : (
          <ul className="divide-y divide-slate-100">
            {rows.map((b) => {
              const badge = !b.closed_at || !b.acknowledged_at;
              return (
                <li key={b.id} className="space-y-2 py-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-medium">{b.vehicles?.plate} · {b.vehicles?.make} {b.vehicles?.model}</div>
                      <div className="text-sm text-slate-600">
                        Left {formatNairobi(b.opened_at)}
                        {b.closed_at ? ` · back inside ${formatNairobi(b.closed_at)}` : ' · still outside'}
                      </div>
                      {b.hires?.clients && (
                        <div className="text-sm text-slate-600">
                          {b.hires.clients.full_name} · <a className="underline" href={`tel:${b.hires.clients.phone}`}>{b.hires.clients.phone}</a>
                        </div>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      {badge && <Badge tone="red">{b.closed_at ? 'Needs acknowledgement' : 'Outside'}</Badge>}
                      {!b.acknowledged_at
                        ? <Button variant="secondary" onClick={() => setAcking(b)}>Acknowledge</Button>
                        : <span className="text-xs text-slate-500">Acknowledged {formatNairobi(b.acknowledged_at)}</span>}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-1.5 text-xs">
                    {b.notifications.map((n, i) => (
                      <span key={i} title={n.last_error ?? undefined}>
                        <Badge tone={STATUS_TONE[n.status] ?? 'slate'}>
                          {n.kind === 'breach_client' ? 'Client' : 'Owner'} {n.channel === 'sms' ? 'SMS' : 'push'}: {n.status}
                        </Badge>
                      </span>
                    ))}
                    <a className="text-sky-700 underline" target="_blank" rel="noreferrer"
                       href={`https://www.openstreetmap.org/?mlat=${b.exit_lat}&mlon=${b.exit_lon}#map=15/${b.exit_lat}/${b.exit_lon}`}>
                      Exit point
                    </a>
                  </div>
                  {b.ack_note && <p className="text-sm text-slate-600">Note: {b.ack_note}</p>}
                </li>
              );
            })}
          </ul>
        )}
      </Card>
      <AckDialog breach={acking} onClose={() => setAcking(null)} onDone={reload} />
    </>
  );
}

function AckDialog({ breach, onClose, onDone }: { breach: BreachRow | null; onClose: () => void; onDone: () => void }) {
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const save = async () => {
    const { error } = await supabase.rpc('acknowledge_breach', { p_breach: breach!.id, p_note: note });
    if (error) return setError(friendlyError(error));
    setNote('');
    onClose();
    onDone();
  };
  return (
    <Dialog open={!!breach} title="Acknowledge alert" onClose={onClose}>
      <div className="space-y-3">
        {breach && !breach.closed_at && (
          <p className="text-sm text-slate-600">The vehicle is still outside. The red badge clears once it is back inside.</p>
        )}
        <Field label="Note (optional)"><Textarea value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Called client, returning now" /></Field>
        <ErrorText>{error}</ErrorText>
        <Button onClick={save} className="w-full">Acknowledge</Button>
      </div>
    </Dialog>
  );
}
