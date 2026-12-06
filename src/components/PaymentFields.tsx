import { Field, Input, Select } from './ui';
import { isValidMpesaCode, METHOD_LABEL, normaliseReference, parseKes, toNairobiLocalInput } from '../lib/format';
import type { PaymentMethod } from '../lib/types';

export interface PaymentDraft {
  amount: string;
  method: PaymentMethod;
  reference: string;
  receivedAt: string; // datetime-local, Nairobi time
}

export const emptyPayment = (): PaymentDraft => ({
  amount: '',
  method: 'mpesa',
  reference: '',
  receivedAt: toNairobiLocalInput(new Date()),
});

/** Returns an error sentence, or '' when the draft can be saved. */
export function validatePayment(p: PaymentDraft): string {
  if (parseKes(p.amount) === null) return 'Enter the amount received, e.g. 4,000.';
  if (!p.reference.trim()) return 'The payment reference is required.';
  if (p.method === 'mpesa' && !isValidMpesaCode(p.reference)) return 'M-Pesa codes are 10 letters and digits, e.g. QGH7K2LM9P.';
  return '';
}

export function PaymentFields({ value, onChange }: { value: PaymentDraft; onChange: (p: PaymentDraft) => void }) {
  const set = <K extends keyof PaymentDraft>(k: K, v: PaymentDraft[K]) => onChange({ ...value, [k]: v });
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <Field label="Amount (KES)">
        <Input inputMode="decimal" placeholder="4,000" value={value.amount} onChange={(e) => set('amount', e.target.value)} />
      </Field>
      <Field label="Method">
        <Select value={value.method} onChange={(e) => set('method', e.target.value as PaymentMethod)}>
          {Object.entries(METHOD_LABEL).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </Select>
      </Field>
      <Field label="Reference" hint={value.method === 'mpesa' ? 'The M-Pesa confirmation code' : 'Bank or Airtel transaction reference'}>
        <Input
          autoCapitalize="characters"
          value={value.reference}
          onChange={(e) => set('reference', e.target.value)}
          onBlur={(e) => set('reference', normaliseReference(e.target.value))}
        />
      </Field>
      <Field label="Received at">
        <Input type="datetime-local" value={value.receivedAt} onChange={(e) => set('receivedAt', e.target.value)} />
      </Field>
    </div>
  );
}
