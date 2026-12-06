import { useState, type FormEvent, type ReactNode } from 'react';
import { Link, useLocation, useParams } from 'react-router-dom';
import { summarise, TimeLeft } from '../components/HireTime';
import { emptyPayment, PaymentFields, validatePayment } from '../components/PaymentFields';
import { Badge, Button, Card, Dialog, Empty, ErrorText, Field, Input, Loading, Notice, PageHeader, StateBadge, Textarea } from '../components/ui';
import { useAuth } from '../lib/auth';
import { daysChargedAt } from '../lib/hireTime';
import {
  formatKes, formatNairobi, fromNairobiLocalInput, METHOD_LABEL, normaliseReference, parseKes, toNairobiLocalInput,
} from '../lib/format';
import { friendlyError, supabase } from '../lib/supabase';
import { normaliseHire, type HireSummary, type Payment } from '../lib/types';
import { useData, useNow } from '../lib/useData';

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4 py-1.5 text-sm">
      <dt className="text-slate-500">{label}</dt>
      <dd className="num text-right font-medium">{children}</dd>
    </div>
  );
}

export function HireDetailPage() {
  const { id } = useParams();
  const location = useLocation();
  const { isOwner, session } = useAuth();
  const now = useNow(15_000);

  const hire = useData(async () => {
    const res = await supabase.from('hire_summary').select('*').eq('id', id!).maybeSingle();
    return { data: res.data ? normaliseHire(res.data) : null, error: res.error };
  }, [id]);
  const payments = useData(
    () => supabase.from('payments').select('*').eq('hire_id', id!).order('received_at', { ascending: false }),
    [id],
  );
  const reloadAll = () => Promise.all([hire.reload(), payments.reload()]);

  const [payment, setPayment] = useState(emptyPayment());
  const [payError, setPayError] = useState((location.state as { paymentError?: string } | null)?.paymentError ?? '');
  const [payBusy, setPayBusy] = useState(false);
  const [returning, setReturning] = useState(false);
  const [reversing, setReversing] = useState<Payment | null>(null);
  const [settling, setSettling] = useState(false);

  if (hire.loading && !hire.data) return <Loading />;
  const h = hire.data as HireSummary | null;
  if (!h) return <ErrorText>{hire.error || 'Hire not found.'}</ErrorText>;
  const s = summarise(h, now);
  const list = (payments.data ?? []) as Payment[];
  const reversed = new Set(list.filter((p) => p.reverses_payment_id).map((p) => p.reverses_payment_id));

  const logPayment = async (e: FormEvent) => {
    e.preventDefault();
    const msg = validatePayment(payment);
    if (msg) return setPayError(msg);
    setPayBusy(true);
    const { error } = await supabase.from('payments').insert({
      hire_id: h.id,
      amount_minor: parseKes(payment.amount),
      method: payment.method,
      reference: normaliseReference(payment.reference),
      received_at: fromNairobiLocalInput(payment.receivedAt).toISOString(),
      logged_by: session!.user.id,
    });
    setPayBusy(false);
    if (error) return setPayError(friendlyError(error));
    setPayError('');
    setPayment(emptyPayment());
    reloadAll();
  };

  return (
    <>
      <PageHeader
        title={`${h.plate} · ${h.client_name}`}
        subtitle={<>{h.make} {h.model} · <a href={`tel:${h.client_phone}`} className="underline">{h.client_phone}</a></>}
        actions={<StateBadge state={s.state} />}
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Time and money">
          {s.state !== 'returned' && (
            <p className="mb-3 text-lg font-semibold"><TimeLeft s={s} /></p>
          )}
          <dl className="divide-y divide-slate-100">
            <Row label="Started">{formatNairobi(h.start_at)}</Row>
            <Row label="Daily rate">{formatKes(h.daily_rate_minor)}</Row>
            <Row label="Paid">{formatKes(h.total_paid_minor)}</Row>
            <Row label="Days paid">{s.paidDays}</Row>
            <Row label="Paid until">{formatNairobi(s.paidUntil)}</Row>
            <Row label="Credit">{formatKes(s.creditMinor)}</Row>
            {h.returned_at ? (
              <>
                <Row label="Returned">{formatNairobi(h.returned_at)}</Row>
                <Row label="Days charged">{h.days_charged}</Row>
                <Row label={s.balanceMinor >= 0 ? 'Client owes' : 'Credit due to client'}>
                  <span className={s.balanceMinor > 0 ? 'text-red-700' : s.balanceMinor < 0 ? 'text-emerald-700' : ''}>
                    {formatKes(Math.abs(s.balanceMinor))}
                  </span>
                </Row>
                <Row label="Settled">{h.settled_at ? `${formatNairobi(h.settled_at)}: ${h.settlement_note}` : 'Not yet'}</Row>
              </>
            ) : (
              <Row label="Owed if returned now">
                {s.balanceMinor > 0 ? <span className="text-red-700">{formatKes(s.balanceMinor)}</span> : formatKes(0)}
              </Row>
            )}
          </dl>
          <div className="mt-4 flex flex-wrap gap-2">
            {!h.returned_at && <Button onClick={() => setReturning(true)}>Record return</Button>}
            {isOwner && h.returned_at && !h.settled_at && <Button variant="secondary" onClick={() => setSettling(true)}>Record settlement</Button>}
          </div>
          {s.state === 'due_back' && (
            <Notice>Paid time has ended. A return within the grace window costs no extra day.</Notice>
          )}
        </Card>

        <Card title="Log a payment">
          <form onSubmit={logPayment} className="space-y-3">
            <PaymentFields value={payment} onChange={setPayment} />
            {parseKes(payment.amount) && (
              <p className="text-sm text-slate-600">
                With this payment: {Math.floor((h.total_paid_minor + parseKes(payment.amount)!) / h.daily_rate_minor)} days paid,{' '}
                {formatKes((h.total_paid_minor + parseKes(payment.amount)!) % h.daily_rate_minor)} credit.
              </p>
            )}
            <ErrorText>{payError}</ErrorText>
            <Button type="submit" disabled={payBusy}>{payBusy ? 'Saving…' : 'Save payment'}</Button>
          </form>
        </Card>

        <Card title="Payments" className="lg:col-span-2">
          {list.length === 0 ? <Empty>No payments yet.</Empty> : (
            <ul className="divide-y divide-slate-100">
              {list.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                  <div>
                    <div className="num font-medium">
                      {formatKes(Number(p.amount_minor))} · {METHOD_LABEL[p.method]} · <span className="font-mono">{p.reference}</span>
                    </div>
                    <div className="text-slate-500">
                      {formatNairobi(p.received_at)}
                      {p.reverses_payment_id && <> · Reversal: {p.reason}</>}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {p.reverses_payment_id && <Badge tone="amber">Reversal</Badge>}
                    {reversed.has(p.id) && <Badge>Reversed</Badge>}
                    {isOwner && !p.reverses_payment_id && !reversed.has(p.id) && (
                      <Button variant="ghost" onClick={() => setReversing(p)}>Reverse</Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <p className="mt-4 text-sm"><Link to="/hires" className="underline">Back to hires</Link></p>

      <ReturnDialog open={returning} hire={h} onClose={() => setReturning(false)} onDone={reloadAll} />
      <ReverseDialog payment={reversing} onClose={() => setReversing(null)} onDone={reloadAll} />
      <SettleDialog open={settling} hire={h} balance={s.balanceMinor} onClose={() => setSettling(false)} onDone={reloadAll} />
    </>
  );
}

function ReturnDialog({ open, hire, onClose, onDone }: { open: boolean; hire: HireSummary; onClose: () => void; onDone: () => void }) {
  const [at, setAt] = useState(toNairobiLocalInput(new Date()));
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const returnedAt = fromNairobiLocalInput(at);
  const valid = !Number.isNaN(returnedAt.getTime()) && returnedAt > new Date(hire.start_at);
  const days = valid ? daysChargedAt(new Date(hire.start_at), returnedAt, hire.grace_minutes) : null;
  const balance = days !== null ? days * hire.daily_rate_minor - hire.total_paid_minor : 0;

  const save = async () => {
    setBusy(true);
    const { error } = await supabase.rpc('close_hire', { p_hire: hire.id, p_returned_at: returnedAt.toISOString() });
    setBusy(false);
    if (error) return setError(friendlyError(error));
    onClose();
    onDone();
  };

  return (
    <Dialog open={open} title="Record return" onClose={onClose}>
      <div className="space-y-3">
        <Field label="Returned at">
          <Input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
        </Field>
        {days !== null && (
          <Notice>
            {days} day{days === 1 ? '' : 's'} charged. {balance > 0
              ? `The client owes ${formatKes(balance)}.`
              : balance < 0 ? `${formatKes(-balance)} credit is due back to the client.` : 'Fully paid.'}
          </Notice>
        )}
        <ErrorText>{error}</ErrorText>
        <Button onClick={save} disabled={busy || !valid} className="w-full">Confirm return</Button>
      </div>
    </Dialog>
  );
}

function ReverseDialog({ payment, onClose, onDone }: { payment: Payment | null; onClose: () => void; onDone: () => void }) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const save = async () => {
    if (!reason.trim()) return setError('Give a reason. It is kept in the audit log.');
    const { error } = await supabase.rpc('reverse_payment', { p_payment: payment!.id, p_reason: reason });
    if (error) return setError(friendlyError(error));
    setReason('');
    onClose();
    onDone();
  };
  return (
    <Dialog open={!!payment} title="Reverse payment" onClose={onClose}>
      {payment && (
        <div className="space-y-3">
          <p className="text-sm">
            This adds a negative entry of {formatKes(Number(payment.amount_minor))} for {payment.reference}. The original stays on record.
          </p>
          <Field label="Reason"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
          <ErrorText>{error}</ErrorText>
          <Button variant="danger" onClick={save} className="w-full">Reverse payment</Button>
        </div>
      )}
    </Dialog>
  );
}

function SettleDialog({ open, hire, balance, onClose, onDone }: {
  open: boolean; hire: HireSummary; balance: number; onClose: () => void; onDone: () => void;
}) {
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const save = async () => {
    const { error } = await supabase.rpc('settle_hire', { p_hire: hire.id, p_note: note });
    if (error) return setError(friendlyError(error));
    onClose();
    onDone();
  };
  return (
    <Dialog open={open} title="Record settlement" onClose={onClose}>
      <div className="space-y-3">
        <p className="text-sm">
          {balance > 0 ? `The client owes ${formatKes(balance)}.` : balance < 0 ? `${formatKes(-balance)} is due back to the client.` : 'Nothing is owed either way.'}
        </p>
        <Field label="How was it settled?" hint="For example: refunded KES 2,000 by M-Pesa, code QGH7K2LM9P.">
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <ErrorText>{error}</ErrorText>
        <Button onClick={save} className="w-full">Save</Button>
      </div>
    </Dialog>
  );
}
