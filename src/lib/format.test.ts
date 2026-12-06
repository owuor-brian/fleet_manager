import { expect, test } from 'vitest';
import {
  formatKes, fromNairobiLocalInput, isValidMpesaCode, normaliseKenyanPhone, parseKes, toNairobiLocalInput,
} from './format';

test('parseKes and formatKes', () => {
  expect(parseKes('4,000')).toBe(400_000);
  expect(parseKes('4000.5')).toBe(400_050);
  expect(parseKes('KES 1 500')).toBe(150_000);
  expect(parseKes('0')).toBeNull();
  expect(parseKes('-5')).toBeNull();
  expect(parseKes('1.234')).toBeNull();
  expect(formatKes(400_000)).toBe('KES 4,000');
  expect(formatKes(-150_050)).toBe('−KES 1,500.5');
});

test('normaliseKenyanPhone', () => {
  for (const input of ['0712345678', '712345678', '254712345678', '+254 712 345 678', '0712-345-678']) {
    expect(normaliseKenyanPhone(input)).toBe('+254712345678');
  }
  expect(normaliseKenyanPhone('0110123456')).toBe('+254110123456');
  expect(normaliseKenyanPhone('0212345678')).toBeNull();
  expect(normaliseKenyanPhone('07123')).toBeNull();
});

test('M-Pesa codes', () => {
  expect(isValidMpesaCode(' qgh7k2lm9p ')).toBe(true);
  expect(isValidMpesaCode('QGH7K2LM9')).toBe(false);
  expect(isValidMpesaCode('QGH7K2LM9P1')).toBe(false);
});

test('Nairobi datetime-local round trip', () => {
  const d = new Date('2026-12-05T19:30:00Z');
  expect(toNairobiLocalInput(d)).toBe('2026-12-05T22:30');
  expect(fromNairobiLocalInput('2026-12-05T22:30').toISOString()).toBe(d.toISOString());
});
