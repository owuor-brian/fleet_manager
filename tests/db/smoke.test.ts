import { expect, test } from 'vitest';
import { createTestDb } from './harness';

test('all migrations load', async () => {
  const db = await createTestDb();
  const { rows } = await db.query<{ n: number }>(
    `select count(*)::int as n from information_schema.tables where table_schema = 'public'`,
  );
  expect(rows[0].n).toBeGreaterThan(10);
});
