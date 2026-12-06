import { useMemo, useState, type FormEvent } from 'react';
import { Badge, Button, Card, Dialog, Empty, ErrorText, Field, Input, Loading, PageHeader, Select, Textarea } from '../components/ui';
import { useAuth } from '../lib/auth';
import { formatKes, formatNairobi, parseKes } from '../lib/format';
import { friendlyError, supabase } from '../lib/supabase';
import type { GpsProvider, Vehicle, VehicleRate, VehicleStatus } from '../lib/types';
import { useData } from '../lib/useData';

const STATUS_LABEL: Record<VehicleStatus, string> = {
  available: 'Available',
  on_hire: 'On hire',
  maintenance: 'Maintenance',
  archived: 'Archived',
};
const STATUS_TONE: Record<VehicleStatus, 'green' | 'sky' | 'amber' | 'slate'> = {
  available: 'green',
  on_hire: 'sky',
  maintenance: 'amber',
  archived: 'slate',
};

export function VehiclesPage() {
  const { isOwner } = useAuth();
  const [editing, setEditing] = useState<Vehicle | 'new' | null>(null);
  const [rating, setRating] = useState<Vehicle | null>(null);
  const [showArchived, setShowArchived] = useState(false);

  const data = useData(async () => {
    const [v, r] = await Promise.all([
      supabase.from('vehicles').select('*').order('plate'),
      supabase.from('vehicle_rates').select('*').order('effective_from', { ascending: false }),
    ]);
    return { error: v.error || r.error, data: { vehicles: (v.data ?? []) as Vehicle[], rates: (r.data ?? []) as VehicleRate[] } };
  });

  const currentRate = useMemo(() => {
    const m = new Map<string, number>();
    const now = Date.now();
    for (const r of data.data?.rates ?? []) {
      if (!m.has(r.vehicle_id) && new Date(r.effective_from).getTime() <= now) m.set(r.vehicle_id, Number(r.daily_rate_minor));
    }
    return m;
  }, [data.data]);

  const vehicles = (data.data?.vehicles ?? []).filter((v) => showArchived || v.status !== 'archived');

  return (
    <>
      <PageHeader
        title="Vehicles"
        actions={isOwner && <Button onClick={() => setEditing('new')}>Add vehicle</Button>}
      />
      <label className="mb-3 flex items-center gap-2 text-sm text-slate-600">
        <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} /> Show archived
      </label>
      <ErrorText>{data.error}</ErrorText>
      <Card>
        {data.loading && !data.data ? <Loading /> : vehicles.length === 0 ? <Empty>No vehicles yet.</Empty> : (
          <ul className="divide-y divide-slate-100">
            {vehicles.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <div className="font-medium">{v.plate} <span className="font-normal text-slate-500">· {v.make} {v.model}{v.colour ? `, ${v.colour}` : ''}</span></div>
                  <div className="num text-sm text-slate-600">
                    {currentRate.has(v.id) ? `${formatKes(currentRate.get(v.id)!)} per day` : <span className="text-amber-700">No rate set</span>}
                    {isOwner && (v.gps_device_id ? ` · Tracker ${v.gps_provider === 'protrack' ? 'Protrack' : 'gps-go'} ${v.gps_device_id}` : ' · No tracker')}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={STATUS_TONE[v.status]}>{STATUS_LABEL[v.status]}</Badge>
                  {isOwner && (
                    <>
                      <Button variant="ghost" onClick={() => setRating(v)}>Rate</Button>
                      <Button variant="ghost" onClick={() => setEditing(v)}>Edit</Button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Dialog open={editing !== null} title={editing === 'new' ? 'Add vehicle' : 'Edit vehicle'} onClose={() => setEditing(null)}>
        {editing !== null && (
          <VehicleForm
            vehicle={editing === 'new' ? null : editing}
            onSaved={() => { setEditing(null); data.reload(); }}
          />
        )}
      </Dialog>
      <Dialog open={rating !== null} title={`Daily rate · ${rating?.plate ?? ''}`} onClose={() => setRating(null)}>
        {rating && (
          <RateForm
            vehicle={rating}
            history={(data.data?.rates ?? []).filter((r) => r.vehicle_id === rating.id)}
            onSaved={() => { setRating(null); data.reload(); }}
          />
        )}
      </Dialog>
    </>
  );
}

function VehicleForm({ vehicle, onSaved }: { vehicle: Vehicle | null; onSaved: () => void }) {
  const [form, setForm] = useState({
    plate: vehicle?.plate ?? '',
    make: vehicle?.make ?? '',
    model: vehicle?.model ?? '',
    colour: vehicle?.colour ?? '',
    year: vehicle?.year ? String(vehicle.year) : '',
    status: vehicle?.status ?? 'available',
    gps_provider: (vehicle?.gps_provider ?? '') as GpsProvider | '',
    gps_device_id: vehicle?.gps_device_id ?? '',
    notes: vehicle?.notes ?? '',
  });
  const [error, setError] = useState('');
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const tracker = form.gps_provider && form.gps_device_id.trim();
    const row = {
      plate: form.plate.trim().toUpperCase().replace(/\s+/g, ' '),
      make: form.make.trim(),
      model: form.model.trim(),
      colour: form.colour.trim() || null,
      year: form.year ? Number(form.year) : null,
      status: form.status,
      gps_provider: tracker ? form.gps_provider : null,
      gps_device_id: tracker ? form.gps_device_id.trim() : null,
      notes: form.notes.trim() || null,
      updated_at: new Date().toISOString(),
    };
    const { error } = vehicle
      ? await supabase.from('vehicles').update(row).eq('id', vehicle.id)
      : await supabase.from('vehicles').insert(row);
    if (error) return setError(friendlyError(error));
    onSaved();
  };

  const onHire = vehicle?.status === 'on_hire';
  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Plate"><Input required value={form.plate} onChange={set('plate')} placeholder="KDA 123A" /></Field>
        <Field label="Status" hint={onHire ? 'Changes when the hire is returned.' : undefined}>
          <Select value={form.status} onChange={set('status')} disabled={onHire}>
            {onHire && <option value="on_hire">On hire</option>}
            <option value="available">Available</option>
            <option value="maintenance">Maintenance</option>
            <option value="archived">Archived</option>
          </Select>
        </Field>
        <Field label="Make"><Input required value={form.make} onChange={set('make')} placeholder="Toyota" /></Field>
        <Field label="Model"><Input required value={form.model} onChange={set('model')} placeholder="Axio" /></Field>
        <Field label="Colour"><Input value={form.colour} onChange={set('colour')} /></Field>
        <Field label="Year"><Input inputMode="numeric" value={form.year} onChange={set('year')} /></Field>
        <Field label="Tracker platform">
          <Select value={form.gps_provider} onChange={set('gps_provider')}>
            <option value="">No tracker</option>
            <option value="protrack">Protrack</option>
            <option value="gpsgo">gps-go.com (not connected yet)</option>
          </Select>
        </Field>
        <Field label="Tracker IMEI / device ID">
          <Input value={form.gps_device_id} onChange={set('gps_device_id')} disabled={!form.gps_provider} inputMode="numeric" />
        </Field>
      </div>
      <Field label="Notes"><Textarea value={form.notes} onChange={set('notes')} /></Field>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" className="w-full">Save</Button>
    </form>
  );
}

function RateForm({ vehicle, history, onSaved }: { vehicle: Vehicle; history: VehicleRate[]; onSaved: () => void }) {
  const { session } = useAuth();
  const [amount, setAmount] = useState('');
  const [error, setError] = useState('');

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const minor = parseKes(amount);
    if (minor === null) return setError('Enter the daily rate, e.g. 4,000.');
    const { error } = await supabase
      .from('vehicle_rates')
      .insert({ vehicle_id: vehicle.id, daily_rate_minor: minor, set_by: session!.user.id });
    if (error) return setError(friendlyError(error));
    onSaved();
  };

  return (
    <form onSubmit={submit} className="space-y-3">
      <Field label="New daily rate (KES)" hint="Applies to new hires from now. Hires already running keep their rate.">
        <Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="4,000" />
      </Field>
      <ErrorText>{error}</ErrorText>
      <Button type="submit" className="w-full">Set rate</Button>
      {history.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-medium text-slate-700">History</h3>
          <ul className="num text-sm text-slate-600">
            {history.map((r) => <li key={r.id}>{formatKes(Number(r.daily_rate_minor))} from {formatNairobi(r.effective_from)}</li>)}
          </ul>
        </div>
      )}
    </form>
  );
}
