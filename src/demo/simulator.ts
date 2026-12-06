// Moves the demo cars while the page is open, through the same
// ingest_position function the GPS server functions use. KDA 101A drives up
// Thika Road past the boundary and back, so a breach opens and closes every
// few minutes. Breach messages are marked delivered and shown on screen,
// since the demo sends nothing.
import type { PGlite } from '@electric-sql/pglite';
import { withRole } from './client';
import { YARD } from './seed';

type Point = [number, number]; // lat, lon

interface Route {
  device: string;
  /** Seconds for one full loop. */
  period: number;
  /** Where in the loop the car is when the page opens. */
  offset: number;
  /** Waypoints, evenly spaced in time; the loop returns to the first. */
  points: Point[];
  speed: number;
}

export const ROUTES: Route[] = [
  {
    // Roysambu, up Thika Road past Githurai to Ruiru (outside), wait, back.
    device: '358899050000101',
    period: 480,
    offset: 60,
    speed: 65,
    points: [
      [-1.2186, 36.8869], [-1.205, 36.905], [-1.19, 36.92], [-1.175, 36.935], [-1.16, 36.95],
      [-1.149, 36.96], [-1.149, 36.96], [-1.16, 36.95], [-1.175, 36.935], [-1.19, 36.92], [-1.205, 36.905],
    ],
  },
  {
    // Westlands loop, heading back towards the yard.
    device: '358899050000220',
    period: 600,
    offset: 0,
    speed: 30,
    points: [[-1.2676, 36.8108], [-1.263, 36.802], [-1.258, 36.795], [-1.27, 36.79], [-1.28, 36.8]],
  },
  {
    // Eastleigh and Industrial Area.
    device: '358899050000333',
    period: 720,
    offset: 200,
    speed: 35,
    points: [[-1.274, 36.85], [-1.28, 36.865], [-1.29, 36.87], [-1.305, 36.86], [-1.3, 36.845]],
  },
  {
    // Karen and Langata.
    device: '358899050000444',
    period: 660,
    offset: 100,
    speed: 45,
    points: [[-1.3197, 36.7076], [-1.33, 36.72], [-1.34, 36.74], [-1.33, 36.76], [-1.315, 36.735]],
  },
];

const PARKED: { device: string; at: Point }[] = [{ device: '358899050000666', at: YARD }];

function positionAt(route: Route, seconds: number): { at: Point; moving: boolean } {
  const n = route.points.length;
  const t = (((seconds + route.offset) % route.period) / route.period) * n;
  const i = Math.floor(t);
  const f = t - i;
  const a = route.points[i % n];
  const b = route.points[(i + 1) % n];
  const moving = a[0] !== b[0] || a[1] !== b[1];
  return { at: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], moving };
}

export interface DemoMessage {
  kind: string;
  channel: string;
  recipient: string;
  body: string;
}

/** One step: report every moving car, the parked ones once a minute. Returns messages "sent". */
export async function simulatorTick(db: PGlite, elapsedSeconds: number, nowMs = Date.now(), includeParked = false): Promise<DemoMessage[]> {
  return withRole(db, null, 'service_role', async (tx) => {
    const at = new Date(nowMs).toISOString();
    for (const r of ROUTES) {
      const { at: p, moving } = positionAt(r, elapsedSeconds);
      const jitter = moving ? Math.round(r.speed * (0.8 + Math.random() * 0.4)) : 0;
      await tx.query(`select public.ingest_position('protrack', $1, $2, $3, $4, $5, null, $6)`,
        [r.device, p[0], p[1], at, jitter, moving]);
    }
    if (includeParked) {
      for (const p of PARKED) {
        await tx.query(`select public.ingest_position('protrack', $1, $2, $3, $4, 0, null, false)`, [p.device, p.at[0], p.at[1], at]);
      }
    }
    // Stand-in for the notify function: "send" what the breach queued.
    const { rows } = await tx.query<DemoMessage>(
      `update public.notifications
          set status = 'delivered', attempts = 1, sent_at = now(), provider_message_id = 'demo'
        where status = 'pending'
       returning kind, channel, recipient, body`);
    return rows;
  });
}

/** Start moving the cars. Returns a stop function. */
export function startSimulator(db: PGlite, onMessage: (m: DemoMessage) => void, everyMs = 5000): () => void {
  const started = Date.now();
  let lastParked = 0;
  let busy = false;
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      const now = Date.now();
      const parked = now - lastParked > 60_000;
      if (parked) lastParked = now;
      const sent = await simulatorTick(db, (now - started) / 1000, now, parked);
      sent.forEach(onMessage);
    } catch (e) {
      console.warn('Demo simulator step failed', e);
    } finally {
      busy = false;
    }
  };
  void tick();
  const timer = setInterval(tick, everyMs);
  return () => clearInterval(timer);
}
