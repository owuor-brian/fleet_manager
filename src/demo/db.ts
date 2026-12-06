// Browser side of the demo: a Postgres database (PGlite + PostGIS) kept in
// IndexedDB, built from the same migrations as production.
import { PGlite } from '@electric-sql/pglite';
import { postgis } from '@electric-sql/pglite-postgis';
import { DEMO_EXTRAS_SQL, seedDemo } from './seed';
import { startSimulator, type DemoMessage } from './simulator';
import { SUPABASE_STUB } from './stub';

const DB_NAME = 'fleet-demo';
const SCHEMA_KEY = 'fleet-demo-schema';

const migrationFiles = import.meta.glob('/supabase/migrations/*.sql', { query: '?raw', import: 'default' }) as Record<
  string,
  () => Promise<string>
>;

function hash(text: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 0x01000193);
  return (h >>> 0).toString(36);
}

async function deleteStoredDatabases(): Promise<void> {
  let names: string[] = [`/pglite/${DB_NAME}`];
  try {
    const all = await indexedDB.databases();
    names = all.map((d) => d.name ?? '').filter((n) => n.includes(DB_NAME));
  } catch {
    // indexedDB.databases() is missing in some older browsers.
  }
  await Promise.all(
    names.map((name) => new Promise<void>((resolve) => {
      const req = indexedDB.deleteDatabase(name);
      req.onsuccess = req.onerror = req.onblocked = () => resolve();
    })),
  );
}

export type BootStep = (text: string) => void;

let instance: PGlite | null = null;
let stopSimulator: (() => void) | null = null;

/** Open the saved demo database, or build and seed a new one. */
export async function openDemoDb(step: BootStep): Promise<PGlite> {
  const files = Object.keys(migrationFiles).sort();
  const sql = await Promise.all(files.map((f) => migrationFiles[f]()));
  const version = hash(SUPABASE_STUB + DEMO_EXTRAS_SQL + sql.join('\n'));

  // A changed schema means the saved database no longer fits: start again.
  if (localStorage.getItem(SCHEMA_KEY) !== version) {
    await deleteStoredDatabases();
    localStorage.removeItem(SCHEMA_KEY);
    localStorage.removeItem('fleet-demo-session');
  }

  step('Starting the database…');
  let db: PGlite;
  try {
    db = await PGlite.create(`idb://${DB_NAME}`, { extensions: { postgis }, relaxedDurability: true });
  } catch {
    // Private windows can block IndexedDB; fall back to memory.
    db = await PGlite.create({ extensions: { postgis } });
  }
  await db.exec(`set search_path = public, extensions; set timezone = 'UTC';`);

  const { rows } = await db.query<{ ready: boolean }>(`select to_regclass('public.app_settings') is not null as ready`);
  if (!rows[0].ready) {
    step('Creating tables and rules…');
    await db.exec(SUPABASE_STUB);
    for (let i = 0; i < files.length; i++) {
      try {
        await db.exec(sql[i]);
      } catch (e) {
        throw new Error(`Migration ${files[i]} failed: ${(e as Error).message}`);
      }
    }
    await db.exec(DEMO_EXTRAS_SQL);
    step('Adding sample vehicles, clients and hires…');
    await seedDemo(db);
    await db.exec(`set search_path = public, extensions;`);
    localStorage.setItem(SCHEMA_KEY, version);
  }
  instance = db;
  return db;
}

export function runSimulator(db: PGlite, onMessage: (m: DemoMessage) => void) {
  stopSimulator?.();
  stopSimulator = startSimulator(db, onMessage);
}

/** Throw the demo data away and start fresh. */
export async function resetDemo(): Promise<void> {
  stopSimulator?.();
  try {
    await instance?.close();
  } catch {
    // Already closed.
  }
  localStorage.removeItem(SCHEMA_KEY);
  localStorage.removeItem('fleet-demo-session');
  await deleteStoredDatabases();
  window.location.assign('/');
}
