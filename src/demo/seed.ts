// Sample data for the demo. Everything goes through the real rules: hires,
// payments, reversals and returns are made as the demo owner or staff, and
// positions go through ingest_position, so the audit log and breaches are real.
import type { PGlite, Transaction } from '@electric-sql/pglite';
import { DEMO_OWNER_EMAIL, DEMO_STAFF_EMAIL } from './accounts';
import { withRole } from './client';

/** Demo-only: broadcast changes on the live tables, standing in for Supabase Realtime. */
export const DEMO_EXTRAS_SQL = `
  create or replace function public.demo_broadcast() returns trigger language plpgsql as $$
  begin
    perform pg_notify('demo_changes', json_build_object(
      'table', tg_table_name,
      'event', tg_op,
      'new', case when tg_op <> 'DELETE' then to_jsonb(new) - 'geom' end,
      'old', case when tg_op <> 'INSERT' then to_jsonb(old) - 'geom' end
    )::text);
    return null;
  end $$;
  create trigger demo_broadcast after insert or update or delete on public.vehicle_geo_state
    for each row execute function public.demo_broadcast();
  create trigger demo_broadcast after insert or update or delete on public.breaches
    for each row execute function public.demo_broadcast();
  create trigger demo_broadcast after insert or update or delete on public.notifications
    for each row execute function public.demo_broadcast();
`;

/** A rough outline of Nairobi County. The owner would draw the real one. */
export const DEMO_BOUNDARY = {
  type: 'Polygon',
  coordinates: [[
    [36.665, -1.31], [36.69, -1.245], [36.735, -1.215], [36.79, -1.19], [36.845, -1.17],
    [36.89, -1.165], [36.915, -1.185], [36.97, -1.205], [37.05, -1.23], [37.1, -1.27],
    [37.06, -1.32], [36.98, -1.34], [36.93, -1.35], [36.88, -1.37], [36.83, -1.385],
    [36.77, -1.365], [36.72, -1.375], [36.68, -1.35], [36.665, -1.31],
  ]],
};

export const YARD: [number, number] = [-1.3005, 36.783]; // Ngong Road

export interface DemoVehicle {
  plate: string;
  make: string;
  model: string;
  colour: string;
  year: number;
  rate: number; // KES per day
  provider: 'protrack' | 'gpsgo' | null;
  device: string | null;
  status?: 'maintenance';
}

export const DEMO_VEHICLES: DemoVehicle[] = [
  { plate: 'KDA 101A', make: 'Toyota', model: 'Axio', colour: 'Silver', year: 2017, rate: 4500, provider: 'protrack', device: '358899050000101' },
  { plate: 'KCB 220B', make: 'Mazda', model: 'Demio', colour: 'Red', year: 2016, rate: 3500, provider: 'protrack', device: '358899050000220' },
  { plate: 'KCD 333C', make: 'Nissan', model: 'X-Trail', colour: 'Black', year: 2018, rate: 6000, provider: 'protrack', device: '358899050000333' },
  { plate: 'KCE 444D', make: 'Toyota', model: 'Land Cruiser Prado', colour: 'White', year: 2019, rate: 12000, provider: 'protrack', device: '358899050000444' },
  { plate: 'KBZ 555E', make: 'Subaru', model: 'Forester', colour: 'Blue', year: 2015, rate: 5000, provider: 'protrack', device: '358899050000555' },
  { plate: 'KCF 666F', make: 'Toyota', model: 'Vitz', colour: 'White', year: 2016, rate: 3000, provider: 'protrack', device: '358899050000666' },
  { plate: 'KCG 777G', make: 'Honda', model: 'Fit', colour: 'Grey', year: 2017, rate: 3200, provider: 'gpsgo', device: 'GG-77701' },
  { plate: 'KCH 888H', make: 'Toyota', model: 'Probox', colour: 'White', year: 2014, rate: 2800, provider: null, device: null, status: 'maintenance' },
];

const CLIENTS = [
  { full_name: 'Brian Kiprop', phone: '+254712000101', national_id: '30111222', licence_number: 'DL-0101' },
  { full_name: 'Aisha Mohamed', phone: '+254722000202', national_id: '28333444', licence_number: 'DL-0202' },
  { full_name: 'Samuel Mwangi', phone: '+254733000303', national_id: '25555666', licence_number: 'DL-0303' },
  { full_name: 'Grace Akinyi', phone: '+254711000404', national_id: '31777888', licence_number: 'DL-0404' },
  { full_name: 'Joseph Ochieng', phone: '+254701000505', national_id: '27999000', licence_number: 'DL-0505' },
  { full_name: 'Mercy Njeri', phone: '+254745000606', national_id: '33121314', licence_number: 'DL-0606' },
  { full_name: 'David Kamau', phone: '+254110000707', national_id: '29151617', licence_number: 'DL-0707' },
];

const H = 3_600_000;
const D = 24 * H;
const iso = (ms: number) => new Date(ms).toISOString();

async function q<T = Record<string, unknown>>(tx: Transaction, sql: string, params: unknown[] = []): Promise<T[]> {
  return (await tx.query<T>(sql, params)).rows;
}

/** Fill an empty, migrated database with a believable fleet. `now` is for tests. */
export async function seedDemo(db: PGlite, now = Date.now()): Promise<void> {
  // People and company settings (superuser, as the Supabase dashboard would).
  const [owner, staff] = await db.transaction(async (tx) => {
    const make = async (email: string, name: string, role: string, phone: string) => {
      const [u] = await q<{ id: string }>(tx,
        `insert into auth.users (email, raw_user_meta_data, raw_app_meta_data)
         values ($1, jsonb_build_object('full_name', $2::text), jsonb_build_object('role', $3::text)) returning id`,
        [email, name, role]);
      await tx.query('update public.profiles set phone = $1 where id = $2', [phone, u.id]);
      return u.id;
    };
    const o = await make(DEMO_OWNER_EMAIL, 'Wanjiku (Owner)', 'owner', '+254700111222');
    const s = await make(DEMO_STAFF_EMAIL, 'Otieno (Staff)', 'staff', '+254700333444');
    await tx.query(`update public.app_settings set company_name = 'Demo Car Hire'`);
    return [o, s];
  });

  // Owner: boundary, vehicles and rates.
  const vehicleId = await withRole(db, owner, 'authenticated', async (tx) => {
    await tx.query(`select public.set_geofence($1, $2)`, ['Nairobi County (approximate)', JSON.stringify(DEMO_BOUNDARY)]);
    const ids = new Map<string, string>();
    for (const v of DEMO_VEHICLES) {
      const [row] = await q<{ id: string }>(tx,
        `insert into public.vehicles (plate, make, model, colour, year, gps_provider, gps_device_id, status)
         values ($1, $2, $3, $4, $5, $6, $7, coalesce($8::public.vehicle_status, 'available')) returning id`,
        [v.plate, v.make, v.model, v.colour, v.year, v.provider, v.device, v.status ?? null]);
      await tx.query(
        `insert into public.vehicle_rates (vehicle_id, daily_rate_minor, effective_from) values ($1, $2, $3)`,
        [row.id, v.rate * 100, iso(now - 60 * D)]);
      ids.set(v.plate, row.id);
    }
    return ids;
  });

  // Staff: clients, hires and payments, as at the counter.
  const hire = await withRole(db, staff, 'authenticated', async (tx) => {
    const client = new Map<string, string>();
    for (const c of CLIENTS) {
      const [row] = await q<{ id: string }>(tx,
        `insert into public.clients (full_name, phone, national_id, licence_number) values ($1, $2, $3, $4) returning id`,
        [c.full_name, c.phone, c.national_id, c.licence_number]);
      client.set(c.full_name, row.id);
    }
    const hires = new Map<string, string>();
    const start = async (key: string, plate: string, who: string, startMs: number, notes: string | null = null) => {
      const [row] = await q<{ id: string }>(tx,
        `insert into public.hires (vehicle_id, client_id, start_at, notes) values ($1, $2, $3, $4) returning id`,
        [vehicleId.get(plate), client.get(who), iso(startMs), notes]);
      hires.set(key, row.id);
      return row.id;
    };
    const pay = (hireId: string, kes: number, method: string, ref: string, at: number) =>
      tx.query(
        `insert into public.payments (hire_id, amount_minor, method, reference, received_at) values ($1, $2, $3, $4, $5)`,
        [hireId, kes * 100, method, ref, iso(at)]);

    // Returned last week, 3 days and 1 hour: inside the 2 h grace, so 3 days charged.
    const done = await start('returned', 'KCF 666F', 'Mercy Njeri', now - 9 * D);
    await pay(done, 9000, 'mpesa', 'RKT4H7QW2Z', now - 9 * D + 10 * 60_000);
    await tx.query('select public.close_hire($1, $2)', [done, iso(now - 6 * D + H)]);

    // Active: 1 day 2 h in, paid 4 days.
    const a = await start('active', 'KDA 101A', 'Brian Kiprop', now - D - 2 * H, 'Upcountry trip planned, told to stay in Nairobi.');
    await pay(a, 13500, 'mpesa', 'SLK8M2PQ4R', now - D - 2 * H + 5 * 60_000);
    await pay(a, 4500, 'mpesa', 'SMP2X8VC5T', now - 20 * 60_000); // topped up a day just now

    // Due back: 2 days paid, the paid time ended 1 hour ago (in the grace period).
    const g = await start('grace', 'KCB 220B', 'Aisha Mohamed', now - 2 * D - H);
    await pay(g, 7000, 'airtel_money', 'AM2612345678', now - 2 * D - H + 3 * 60_000);

    // Overdue: 3 days paid plus KES 2,000 credit, paid time ended 30 hours ago.
    const o = await start('overdue', 'KCD 333C', 'Samuel Mwangi', now - 4 * D - 6 * H);
    await pay(o, 12000, 'mpesa', 'SBN3K9TX7V', now - 4 * D - 6 * H + 8 * 60_000);
    await pay(o, 6000, 'mpesa', 'SCQ7J4WE1L', now - 3 * D);
    await pay(o, 2000, 'mpesa', 'SDZ1P6RY8N', now - 2 * D);

    // Active, paid by bank transfer.
    const b = await start('bank', 'KCE 444D', 'Grace Akinyi', now - 6 * H, 'Corporate client.');
    await pay(b, 60000, 'bank_transfer', 'FT26340XK12', now - 5 * H);
    await pay(b, 24000, 'bank_transfer', 'FT26340XK97', now - 10 * 60_000); // extended by 2 days

    // Active, one payment logged twice by mistake (the owner reverses it below).
    const r = await start('reversal', 'KBZ 555E', 'Joseph Ochieng', now - 3 * D);
    await pay(r, 10000, 'mpesa', 'SEF5T2GH9K', now - 3 * D + 15 * 60_000);
    await pay(r, 10000, 'bank_transfer', 'EQ-0091-2245', now - 3 * D + 20 * 60_000);
    await pay(r, 10000, 'mpesa', 'SGH8W3NB6D', now - D);
    return hires;
  });

  // Owner: settle the returned hire and reverse the duplicate payment.
  await withRole(db, owner, 'authenticated', async (tx) => {
    await tx.query('select public.settle_hire($1, $2)', [hire.get('returned'), 'Paid in full, car returned clean.']);
    const [dup] = await q<{ id: string }>(tx, `select id from public.payments where reference = 'EQ-0091-2245'`);
    await tx.query('select public.reverse_payment($1, $2)', [dup.id, 'Same money logged twice (also paid by M-Pesa).']);
  });

  // Tracker history, as the GPS functions would deliver it.
  await withRole(db, null, 'service_role', async (tx) => {
    const ingest = (device: string, lat: number, lon: number, at: number, speed = 0) =>
      tx.query(`select public.ingest_position('protrack', $1, $2, $3, $4, $5, null, $6)`,
        [device, lat, lon, iso(at), speed, speed > 0]);

    // KCD 333C went to Athi River yesterday: a breach that is closed but not
    // yet acknowledged, so its red badge is still showing.
    const kcd = '358899050000333';
    await ingest(kcd, -1.33, 36.88, now - 21 * H, 50);
    await ingest(kcd, -1.42, 36.97, now - 20 * H, 70);
    await ingest(kcd, -1.43, 36.98, now - 20 * H + 90_000, 40);
    await ingest(kcd, -1.44, 36.985, now - 20 * H + 180_000, 0);
    await ingest(kcd, -1.33, 36.88, now - 18 * H, 45);
    // KBZ 555E's tracker went quiet 3 hours ago: shown as stale.
    await ingest('358899050000555', -1.2195, 36.8865, now - 3 * H, 0);
    // KCF 666F is parked at the yard.
    await ingest('358899050000666', YARD[0], YARD[1], now - 5 * 60_000, 0);
    // The owner had no push subscription, so alerts went by SMS; mark them delivered.
    await tx.query(`update public.notifications set status = 'delivered', attempts = 1, sent_at = now(), provider_message_id = 'demo'`);
  });
}
