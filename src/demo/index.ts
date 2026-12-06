// Demo mode: the whole app runs in the browser on sample data, with no
// Supabase project. Turned on by VITE_DEMO=true (npm run demo).
import type { PGlite } from '@electric-sql/pglite';
import { DemoBackend } from './client';
import type { DemoMessage } from './simulator';

export const demoMode = import.meta.env.VITE_DEMO === 'true';

let resolveDb: (db: PGlite) => void;
const dbReady = new Promise<PGlite>((r) => (resolveDb = r));

export const demoBackend = demoMode ? new DemoBackend(() => dbReady, localStorage) : null;

let booting: Promise<void> | null = null;

/** Load the database code (only in demo mode), open or build the database, start the cars. */
export function bootDemo(step: (text: string) => void): Promise<void> {
  booting ??= (async () => {
    step('Loading the demo database…');
    const mod = await import('./db');
    const db = await mod.openDemoDb(step);
    resolveDb(db);
    mod.runSimulator(db, (m: DemoMessage) => window.dispatchEvent(new CustomEvent<DemoMessage>('demo-message', { detail: m })));
  })();
  return booting;
}

export async function resetDemo(): Promise<void> {
  const mod = await import('./db');
  await mod.resetDemo();
}
