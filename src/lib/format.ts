// Money, phone and reference helpers for Kenya. Money is integer KES cents.

const kes = new Intl.NumberFormat('en-KE', { maximumFractionDigits: 2, minimumFractionDigits: 0 });

export function formatKes(minor: number): string {
  const sign = minor < 0 ? '−' : '';
  return `${sign}KES ${kes.format(Math.abs(minor) / 100)}`;
}

/** "4,000" or "4000.50" -> 400050. Returns null when not a positive amount. */
export function parseKes(input: string): number | null {
  const clean = input.replace(/[,\s]/g, '').replace(/^KES/i, '');
  if (!/^\d+(\.\d{1,2})?$/.test(clean)) return null;
  const [whole, frac = ''] = clean.split('.');
  const minor = Number(whole) * 100 + Number(frac.padEnd(2, '0'));
  return minor > 0 && Number.isSafeInteger(minor) ? minor : null;
}

/** Accepts 0712345678, 712345678, 254712345678, +254 712 345 678 and 01xx numbers. */
export function normaliseKenyanPhone(input: string): string | null {
  const digits = input.replace(/[\s\-()]/g, '').replace(/^\+/, '');
  let local: string;
  if (/^254[17]\d{8}$/.test(digits)) local = digits.slice(3);
  else if (/^0[17]\d{8}$/.test(digits)) local = digits.slice(1);
  else if (/^[17]\d{8}$/.test(digits)) local = digits;
  else return null;
  return `+254${local}`;
}

export function normaliseReference(input: string): string {
  return input.trim().replace(/\s+/g, '').toUpperCase();
}

/** M-Pesa transaction codes are 10 letters and digits, e.g. QGH7K2LM9P. */
export function isValidMpesaCode(ref: string): boolean {
  return /^[A-Z0-9]{10}$/.test(normaliseReference(ref));
}

const nairobi = new Intl.DateTimeFormat('en-KE', {
  timeZone: 'Africa/Nairobi',
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
});

export function formatNairobi(value: string | Date | null | undefined): string {
  if (!value) return '—';
  return nairobi.format(typeof value === 'string' ? new Date(value) : value);
}

/** Value for <input type="datetime-local"> in Nairobi time (UTC+3, no DST). */
export function toNairobiLocalInput(d: Date): string {
  const shifted = new Date(d.getTime() + 3 * 60 * 60 * 1000);
  return shifted.toISOString().slice(0, 16);
}

/** Inverse of toNairobiLocalInput. */
export function fromNairobiLocalInput(value: string): Date {
  return new Date(`${value}:00+03:00`);
}

export const METHOD_LABEL: Record<string, string> = {
  mpesa: 'M-Pesa',
  airtel_money: 'Airtel Money',
  bank_transfer: 'Bank transfer',
};
