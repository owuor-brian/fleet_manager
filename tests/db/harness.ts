// Loads the real migrations into an in-process Postgres (PGlite + PostGIS)
// with a minimal stand-in for Supabase's auth schema and roles, so RLS,
// triggers and functions can be tested without Docker.
import { PGlite } from '@electric-sql/pglite';
import { postgis } from '@electric-sql/pglite-postgis';
import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const MIGRATIONS = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'supabase', 'migrations');

import { SUPABASE_STUB } from '../../src/demo/stub';

export type Db = PGlite;

export async function createTestDb(): Promise<Db> {
  const db = new PGlite({ extensions: { postgis } });
  await db.exec(SUPABASE_STUB);
  for (const file of readdirSync(MIGRATIONS).filter((f) => f.endsWith('.sql')).sort()) {
    try {
      await db.exec(readFileSync(join(MIGRATIONS, file), 'utf8'));
    } catch (e) {
      throw new Error(`Migration ${file} failed: ${(e as Error).message}`);
    }
  }
  return db;
}

export async function createUser(db: Db, role: 'owner' | 'staff', name: string, phone?: string): Promise<string> {
  await asSuperuser(db);
  const { rows } = await db.query<{ id: string }>(
    `insert into auth.users (email, raw_user_meta_data, raw_app_meta_data)
     values ($1, jsonb_build_object('full_name', $2::text), jsonb_build_object('role', $3::text)) returning id`,
    [`${name.toLowerCase()}@example.test`, name, role],
  );
  if (phone) await db.query('update public.profiles set phone = $1 where id = $2', [phone, rows[0].id]);
  return rows[0].id;
}

/** Act as a logged-in user: role authenticated with auth.uid() = userId. */
export async function asUser(db: Db, userId: string) {
  await db.exec('reset role');
  await db.query(`select set_config('request.jwt.claim.sub', $1, false)`, [userId]);
  await db.exec('set role authenticated');
}

/** Act as the edge functions do: service role, no user. */
export async function asService(db: Db) {
  await db.exec('reset role');
  await db.query(`select set_config('request.jwt.claim.sub', '', false)`);
  await db.exec('set role service_role');
}

export async function asSuperuser(db: Db) {
  await db.exec('reset role');
  await db.query(`select set_config('request.jwt.claim.sub', '', false)`);
}

export async function one<T = any>(db: Db, sql: string, params: unknown[] = []): Promise<T> {
  const { rows } = await db.query<T>(sql, params);
  return rows[0];
}

export async function all<T = any>(db: Db, sql: string, params: unknown[] = []): Promise<T[]> {
  const { rows } = await db.query<T>(sql, params);
  return rows;
}
