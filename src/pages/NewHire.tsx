import { useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { emptyPayment, PaymentFields, validatePayment } from '../components/PaymentFields';
import { ClientForm } from './Clients';
import { Button, Card, Dialog, ErrorText, Field, Input, Loading, Notice, PageHeader, Select } from '../components/ui';
import { useAuth } from '../lib/auth';
import { formatKes, fromNairobiLocalInput, normaliseReference, parseKes, toNairobiLocalInput } from '../lib/format';
import { friendlyError, supabase } from '../lib/supabase';
import type { Client, Vehicle } from '../lib/types';
import { useData } from '../lib/useData';

interface VehicleWithRate extends Vehicle {
  rate: number | null;
}

export function NewHirePage() {
  const nav = useNavigate();
  const { session } = useAuth();
  const [vehicleId, setVehicleId] = useState('');
  const [clientId, setClientId] = useState('');
  const [clientSearch, setClientSearch] = useState('');
  const [startAt, setStartAt] = useState(toNairobiLocalInput(new Date()));
  const [withPayment, setWithPayment] = useState(true);
  const [payment, setPayment] = useState(emptyPayment());
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [addingClient, setAddingClient] = useState(false);

  const vehicles = useData(async () => {
    const [v, r] = await Promise.all([
      supabase.from('vehicles').select('*').eq('status', 'available').order('plate'),
      supabase.from('vehicle_rates').select('vehicle_id, daily_rate_minor, effective_from').lte('effective_from', new Date().toISOString()).order('effective_from', { ascending: false }),
    ]);
    const latest = new Map<string, number>();
    for (const row of r.data ?? []) if (!latest.has(row.vehicle_id)) latest.set(row.vehicle_id, Number(row.daily_rate_minor));
    return {
      error: v.error || r.error,
      data: ((v.data ?? []) as Vehicle[]).map((x) => ({ ...x, rate: latest.get(x.id) ?? null })) as VehicleWithRate[],
    };
  });

  const clients = useData(() => supabase.from('clients').select('*').order('full_name').limit(500));

  const filteredClients = useMemo(() => {
    const term = clientSearch.trim().toLowerCase();
    const list = (clients.data ?? []) as Client[];
    return term ? list.filter((c) => `${c.full_name} ${c.phone} ${c.national_id ?? ''}`.toLowerCase().includes(term)) : list;
  }, [clients.data, clientSearch]);

  const vehicle = vehicles.data?.find((v) => v.id === vehicleId);
  const amount = parseKes(payment.amount);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    if (!vehicle) return setError('Choose a vehicle.');
    if (vehicle.rate === null) return setError('This vehicle has no daily rate yet. Ask the owner to set one.');
    if (!clientId) return setError('Choose or add a client.');
    if (withPayment) {
      const msg = validatePayment(payment);
      if (msg) return setError(msg);
    }
    setBusy(true);
    const { data: hire, error: hErr } = await supabase
      .from('hires')
      .insert({ vehicle_id: vehicleId, client_id: clientId, start_at: fromNairobiLocalInput(startAt).toISOString(), notes: notes || null })
      .select('id')
      .single();
    if (hErr || !hire) {
      setBusy(false);
      return setError(friendlyError(hErr));
    }
    if (withPayment) {
      const { error: pErr } = await supabase.from('payments').insert({
        hire_id: hire.id,
        amount_minor: amount,
        method: payment.method,
        reference: normaliseReference(payment.reference),
        received_at: fromNairobiLocalInput(payment.receivedAt).toISOString(),
        logged_by: session!.user.id,
      });
      if (pErr) {
        // The hire exists; send the user there to retry the payment.
        nav(`/hires/${hire.id}`, { state: { paymentError: friendlyError(pErr) } });
        return;
      }
    }
    nav(`/hires/${hire.id}`);
  };

  if (vehicles.loading && !vehicles.data) return <Loading />;

  return (
    <>
      <PageHeader title="New hire" />
      <form onSubmit={submit} className="space-y-4">
        <Card title="Vehicle and client">
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Vehicle" hint={vehicle?.rate != null ? `Daily rate ${formatKes(vehicle.rate)}` : undefined}>
              <Select value={vehicleId} onChange={(e) => setVehicleId(e.target.value)} required>
                <option value="">Choose an available vehicle</option>
                {vehicles.data?.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.plate} · {v.make} {v.model} {v.rate != null ? `· ${formatKes(v.rate)}/day` : '· no rate set'}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Start">
              <Input type="datetime-local" value={startAt} onChange={(e) => setStartAt(e.target.value)} required />
            </Field>
            <Field label="Find client">
              <Input placeholder="Name, phone or ID" value={clientSearch} onChange={(e) => setClientSearch(e.target.value)} />
            </Field>
            <Field label="Client">
              <div className="flex gap-2">
                <Select value={clientId} onChange={(e) => setClientId(e.target.value)} required>
                  <option value="">Choose a client</option>
                  {filteredClients.map((c) => <option key={c.id} value={c.id}>{c.full_name} · {c.phone}</option>)}
                </Select>
                <Button type="button" variant="secondary" onClick={() => setAddingClient(true)}>New</Button>
              </div>
            </Field>
          </div>
          {vehicles.data?.length === 0 && <Notice tone="warn">No vehicles are available right now.</Notice>}
        </Card>

        <Card title="First payment" actions={
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={withPayment} onChange={(e) => setWithPayment(e.target.checked)} /> Record now
          </label>
        }>
          {withPayment ? (
            <>
              <PaymentFields value={payment} onChange={setPayment} />
              {vehicle?.rate && amount ? (
                <p className="mt-3 text-sm text-slate-600">
                  Covers {Math.floor(amount / vehicle.rate)} day{Math.floor(amount / vehicle.rate) === 1 ? '' : 's'}
                  {amount % vehicle.rate > 0 && <>, with {formatKes(amount % vehicle.rate)} held as credit</>}.
                </p>
              ) : null}
            </>
          ) : (
            <Notice tone="warn">Without a payment the hire shows as Due back straight away.</Notice>
          )}
        </Card>

        <Card title="Notes">
          <Input placeholder="Optional" value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Card>

        <ErrorText>{error}</ErrorText>
        <Button type="submit" disabled={busy} className="w-full sm:w-auto">{busy ? 'Saving…' : 'Start hire'}</Button>
      </form>

      <Dialog open={addingClient} title="New client" onClose={() => setAddingClient(false)}>
        <ClientForm
          onSaved={(c) => {
            setAddingClient(false);
            clients.reload().then(() => setClientId(c.id));
          }}
        />
      </Dialog>
    </>
  );
}
