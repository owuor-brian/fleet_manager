import { beforeAll, describe, expect, test } from 'vitest';
import { daysChargedAt } from '../../src/lib/hireTime';
import { all, asService, asSuperuser, asUser, createTestDb, createUser, one, type Db } from './harness';

const RATE = 400_000; // KES 4,000.00 in cents
const H = 3600_000;

let db: Db;
let owner: string;
let staff: string;
let client: string;
let plateNo = 100;

// Rough Nairobi box for tests; the real boundary is drawn by the owner.
const NAIROBI = {
  type: 'Polygon',
  coordinates: [[[36.65, -1.45], [37.10, -1.45], [37.10, -1.15], [36.65, -1.15], [36.65, -1.45]]],
};
const INSIDE = { lat: -1.2921, lon: 36.8219 };
const OUTSIDE = { lat: -1.0, lon: 37.2 };

async function newVehicle(opts: { device?: string } = {}): Promise<string> {
  await asUser(db, owner);
  const v = await one<{ id: string }>(db,
    `insert into vehicles (plate, make, model, gps_provider, gps_device_id)
     values ($1, 'Toyota', 'Axio', $2, $3) returning id`,
    [`KDA ${plateNo++}A`, opts.device ? 'protrack' : null, opts.device ?? null]);
  await db.query(`insert into vehicle_rates (vehicle_id, daily_rate_minor, set_by) values ($1, $2, $3)`, [v.id, RATE, owner]);
  return v.id;
}

async function newHire(vehicleId: string, hoursAgo: number): Promise<string> {
  await asUser(db, staff);
  const h = await one<{ id: string }>(db,
    `insert into hires (vehicle_id, client_id, start_at, daily_rate_minor)
     values ($1, $2, now() - make_interval(secs => $3), 1) returning id`,
    [vehicleId, client, hoursAgo * 3600]);
  return h.id;
}

let refNo = 0;
async function pay(hireId: string, amount: number, as = staff): Promise<string> {
  await asUser(db, as);
  const ref = `QA${String(refNo++).padStart(8, '0')}`;
  const p = await one<{ id: string }>(db,
    `insert into payments (hire_id, amount_minor, method, reference, logged_by)
     values ($1, $2, 'mpesa', $3, $4) returning id`, [hireId, amount, ref, as]);
  return p.id;
}

const summary = async (hireId: string) => {
  await asUser(db, staff);
  return one(db, 'select * from hire_summary where id = $1', [hireId]);
};

beforeAll(async () => {
  db = await createTestDb();
  owner = await createUser(db, 'owner', 'Olive', '+254711000001');
  staff = await createUser(db, 'staff', 'Sam');
  await asUser(db, staff);
  client = (await one<{ id: string }>(db,
    `insert into clients (full_name, phone) values ('Carol Client', '+254722000002') returning id`)).id;
});

describe('roles', () => {
  test('profile roles come from app metadata', async () => {
    await asSuperuser(db);
    expect((await one(db, 'select role from profiles where id = $1', [owner])).role).toBe('owner');
    expect((await one(db, 'select role from profiles where id = $1', [staff])).role).toBe('staff');
  });

  test('staff cannot add vehicles or change rates', async () => {
    const v = await newVehicle();
    await asUser(db, staff);
    await expect(db.query(`insert into vehicles (plate, make, model) values ('KDB 1B', 'x', 'y')`)).rejects.toThrow(/row-level security/);
    await expect(db.query(`insert into vehicle_rates (vehicle_id, daily_rate_minor, set_by) values ($1, 1, $2)`, [v, staff]))
      .rejects.toThrow(/row-level security/);
  });

  test('staff cannot change their own role', async () => {
    await asUser(db, staff);
    await db.query(`update profiles set role = 'owner' where id = $1`, [staff]);
    await asSuperuser(db);
    expect((await one(db, 'select role from profiles where id = $1', [staff])).role).toBe('staff');
  });

  test('the last owner cannot be demoted', async () => {
    await asUser(db, owner);
    await expect(db.query(`update profiles set role = 'staff' where id = $1`, [owner])).rejects.toThrow(/active owner/);
  });

  test('client phone must be a Kenyan mobile number', async () => {
    await asUser(db, staff);
    await expect(db.query(`insert into clients (full_name, phone) values ('X', '0712345678')`)).rejects.toThrow(/check constraint/);
  });
});

describe('hires', () => {
  test('rate is copied from the vehicle, whatever the caller sends', async () => {
    const v = await newVehicle();
    const h = await newHire(v, 1);
    expect(Number((await summary(h)).daily_rate_minor)).toBe(RATE);
    await asUser(db, staff);
    expect((await one(db, 'select status from vehicles where id = $1', [v])).status).toBe('on_hire');
  });

  test('a later rate change does not alter an existing hire', async () => {
    const v = await newVehicle();
    const h = await newHire(v, 1);
    await asUser(db, owner);
    await db.query(`insert into vehicle_rates (vehicle_id, daily_rate_minor, set_by) values ($1, 999900, $2)`, [v, owner]);
    expect(Number((await summary(h)).daily_rate_minor)).toBe(RATE);
  });

  test('one open hire per vehicle', async () => {
    const v = await newVehicle();
    await newHire(v, 1);
    await expect(newHire(v, 1)).rejects.toThrow(/not available/);
  });

  test('staff cannot edit a hire directly', async () => {
    const v = await newVehicle();
    const h = await newHire(v, 1);
    await asUser(db, staff);
    await db.query(`update hires set daily_rate_minor = 1 where id = $1`, [h]);
    expect(Number((await summary(h)).daily_rate_minor)).toBe(RATE);
  });
});

describe('rental time (rolling 24 h, grace at final return only)', () => {
  test.each([
    { hoursAgo: 23, paid: RATE, state: 'active' },
    { hoursAgo: 25, paid: RATE, state: 'due_back' },
    { hoursAgo: 27, paid: RATE, state: 'overdue' },
    { hoursAgo: 47, paid: 2 * RATE, state: 'active' },
    { hoursAgo: 1, paid: 0, state: 'due_back' },
  ])('$hoursAgo h after start with $paid paid is $state', async ({ hoursAgo, paid, state }) => {
    const h = await newHire(await newVehicle(), hoursAgo);
    if (paid) await pay(h, paid);
    expect((await summary(h)).state).toBe(state);
  });

  test('paying another day while Due back extends from paid_until, not from the end of grace', async () => {
    const h = await newHire(await newVehicle(), 25);
    await pay(h, RATE);
    const s1 = await summary(h);
    await pay(h, RATE);
    const s2 = await summary(h);
    expect(new Date(s2.paid_until).getTime() - new Date(s1.paid_until).getTime()).toBe(24 * H);
    expect(s2.state).toBe('active');
  });

  test.each([
    { mins: 23 * 60, days: 1 },
    { mins: 25 * 60 + 59, days: 1 },
    { mins: 26 * 60 + 1, days: 2 },
    { mins: 49 * 60 + 59, days: 2 },
    { mins: 50 * 60 + 1, days: 3 },
  ])('return after $mins minutes is charged $days day(s)', async ({ mins, days }) => {
    const v = await newVehicle();
    const h = await newHire(v, mins / 60 + 1);
    await asUser(db, staff);
    await db.query(`select close_hire($1, (select start_at from hires where id = $1) + make_interval(mins => $2))`, [h, mins]);
    const s = await summary(h);
    expect(s.days_charged).toBe(days);
    expect(s.state).toBe('returned');
    expect((await one(db, 'select status from vehicles where id = $1', [v])).status).toBe('available');
  });

  test('database and app agree on days charged at every minute boundary', async () => {
    await asSuperuser(db);
    const start = new Date('2026-12-01T09:00:00Z');
    const cases = [0, 1, 60, 1439, 1440, 1559, 1560, 1561, 2999, 3000, 3001, 10_000].map((m) => m * 60_000);
    for (const ms of cases) {
      const ret = new Date(start.getTime() + ms + 1000);
      const { days } = await one(db, 'select days_charged_at($1, $2, 120) as days', [start.toISOString(), ret.toISOString()]);
      expect(days).toBe(daysChargedAt(start, ret, 120));
    }
  });
});

describe('payments', () => {
  test('leftover is held as credit and completes a later day', async () => {
    const h = await newHire(await newVehicle(), 1);
    await pay(h, 600_000);
    let s = await summary(h);
    expect(s.paid_days).toBe(1);
    expect(Number(s.credit_minor)).toBe(200_000);
    await pay(h, 200_000);
    s = await summary(h);
    expect(s.paid_days).toBe(2);
    expect(Number(s.credit_minor)).toBe(0);
  });

  test('balance at return: owed and refundable', async () => {
    const h1 = await newHire(await newVehicle(), 30);
    await pay(h1, RATE);
    await asUser(db, staff);
    await db.query(`select close_hire($1, now())`, [h1]);
    expect(Number((await summary(h1)).balance_minor)).toBe(RATE); // 2 days charged, 1 paid

    const h2 = await newHire(await newVehicle(), 10);
    await pay(h2, 3 * RATE);
    await asUser(db, staff);
    await db.query(`select close_hire($1, now())`, [h2]);
    expect(Number((await summary(h2)).balance_minor)).toBe(-2 * RATE); // credit due back
  });

  test('references are normalised and duplicates blocked', async () => {
    const h = await newHire(await newVehicle(), 1);
    await asUser(db, staff);
    const p = await one(db,
      `insert into payments (hire_id, amount_minor, method, reference, logged_by)
       values ($1, 100, 'mpesa', ' qgh7k2lm9p ', $2) returning reference`, [h, staff]);
    expect(p.reference).toBe('QGH7K2LM9P');
    await expect(db.query(
      `insert into payments (hire_id, amount_minor, method, reference, logged_by) values ($1, 100, 'mpesa', 'QGH7K2LM9P', $2)`,
      [h, staff])).rejects.toThrow(/payments_unique_reference/);
  });

  test('M-Pesa codes must be 10 letters and digits; bank references are free-form', async () => {
    const h = await newHire(await newVehicle(), 1);
    await asUser(db, staff);
    await expect(db.query(
      `insert into payments (hire_id, amount_minor, method, reference, logged_by) values ($1, 100, 'mpesa', 'ABC', $2)`,
      [h, staff])).rejects.toThrow(/check constraint/);
    await db.query(
      `insert into payments (hire_id, amount_minor, method, reference, logged_by) values ($1, 100, 'bank_transfer', 'FT-2026-001', $2)`,
      [h, staff]);
  });

  test('payments cannot be edited or deleted, even by the owner', async () => {
    const h = await newHire(await newVehicle(), 1);
    const p = await pay(h, 100);
    await asUser(db, owner);
    await db.query(`update payments set amount_minor = 1 where id = $1`, [p]); // no policy: changes nothing
    await db.query(`delete from payments where id = $1`, [p]);
    expect(Number((await one(db, 'select amount_minor from payments where id = $1', [p])).amount_minor)).toBe(100);
    await asSuperuser(db);
    await expect(db.query(`update payments set amount_minor = 1 where id = $1`, [p])).rejects.toThrow(/cannot be changed/);
    await expect(db.query(`delete from payments where id = $1`, [p])).rejects.toThrow(/cannot be changed/);
  });

  test('only the owner can reverse, once, with a reason', async () => {
    const h = await newHire(await newVehicle(), 1);
    const p = await pay(h, RATE);
    await asUser(db, staff);
    await expect(db.query(`select reverse_payment($1, 'typo')`, [p])).rejects.toThrow(/Only the owner/);
    await expect(db.query(
      `insert into payments (hire_id, amount_minor, method, reference, logged_by, reverses_payment_id, reason)
       values ($1, -100, 'mpesa', 'X', $2, $3, 'sneaky')`, [h, staff, p])).rejects.toThrow(/row-level security/);
    await asUser(db, owner);
    await db.query(`select reverse_payment($1, 'Wrong hire')`, [p]);
    await expect(db.query(`select reverse_payment($1, 'again')`, [p])).rejects.toThrow(/already been reversed/);
    expect(Number((await summary(h)).total_paid_minor)).toBe(0);
  });
});

describe('location privacy', () => {
  test('staff see no positions, live state, breaches, geofence or audit log', async () => {
    await asUser(db, staff);
    for (const t of ['positions', 'vehicle_geo_state', 'breaches', 'geofences', 'notifications', 'audit_log']) {
      expect((await all(db, `select * from ${t}`)).length, t).toBe(0);
    }
    const live = await all(db, 'select lat, lon, alert_breach_id from vehicle_live');
    expect(live.every((r) => r.lat === null && r.lon === null && r.alert_breach_id === null)).toBe(true);
  });

  test('browsers cannot call the ingest function', async () => {
    await asUser(db, owner);
    await expect(db.query(`select ingest_position('protrack', 'X', 0, 0, now())`)).rejects.toThrow(/permission denied/);
  });
});

describe('geofence and breaches', () => {
  let vehicle: string;
  let hire: string;
  const t0 = Date.now() - 60 * 60_000;
  const at = (s: number) => new Date(t0 + s * 1000).toISOString();
  const ingest = async (pos: { lat: number; lon: number }, s: number, device = 'IMEI-1') => {
    await asService(db);
    return (await one(db, `select ingest_position('protrack', $1, $2, $3, $4) as r`, [device, pos.lat, pos.lon, at(s)])).r;
  };
  const notifications = async () => {
    await asSuperuser(db);
    return all(db, 'select kind, channel, recipient from notifications where breach_id in (select id from breaches where vehicle_id = $1) order by kind', [vehicle]);
  };
  const live = async () => {
    await asUser(db, owner);
    return one(db, 'select * from vehicle_live where vehicle_id = $1', [vehicle]);
  };

  beforeAll(async () => {
    vehicle = await newVehicle({ device: 'IMEI-1' });
    hire = await newHire(vehicle, 2);
    await asUser(db, staff);
    await expect(db.query(`select set_geofence('Nairobi', $1)`, [NAIROBI])).rejects.toThrow(/Only the owner/);
    await asUser(db, owner);
    await db.query(`select set_geofence('Nairobi', $1)`, [NAIROBI]);
  });

  test('unknown devices are ignored', async () => {
    expect(await ingest(INSIDE, 0, 'NOPE')).toBe('unknown_device');
  });

  test('a short trip outside does not alert (debounce)', async () => {
    expect(await ingest(INSIDE, 0)).toBe('inside');
    expect(await ingest(OUTSIDE, 10)).toBe('outside_pending');
    expect(await ingest(OUTSIDE, 40)).toBe('outside_pending'); // 2 points but only 30 s
    expect(await ingest(INSIDE, 50)).toBe('inside');
    expect(await notifications()).toHaveLength(0);
  });

  test('a real exit opens one breach and queues one owner alert and one client warning', async () => {
    expect(await ingest(OUTSIDE, 100)).toBe('outside_pending');
    expect(await ingest(OUTSIDE, 170)).toBe('breach_opened');
    expect(await ingest(OUTSIDE, 200)).toBe('outside');
    expect(await ingest(OUTSIDE, 230)).toBe('outside');
    const n = await notifications();
    expect(n).toEqual([
      { kind: 'breach_client', channel: 'sms', recipient: '+254722000002' },
      { kind: 'breach_owner', channel: 'sms', recipient: '+254711000001' },
    ]);
    const l = await live();
    expect(l.alert_breach_id).not.toBeNull();
    expect(l.geo_state).toBe('outside');
    await asSuperuser(db);
    const b = await one(db, 'select hire_id from breaches where vehicle_id = $1', [vehicle]);
    expect(b.hire_id).toBe(hire);
  });

  test('duplicates and late points do not move the marker', async () => {
    expect(await ingest(OUTSIDE, 230)).toBe('duplicate');
    expect(await ingest(INSIDE, 220)).toBe('history_only');
    expect((await live()).geo_state).toBe('outside');
  });

  test('the red badge stays after returning inside until the owner acknowledges', async () => {
    expect(await ingest(INSIDE, 300)).toBe('breach_closed');
    const l = await live();
    expect(l.geo_state).toBe('inside');
    expect(l.alert_breach_id).not.toBeNull();
    await asUser(db, staff);
    await expect(db.query('select acknowledge_breach($1)', [l.alert_breach_id])).rejects.toThrow(/Only the owner/);
    await asUser(db, owner);
    await db.query(`select acknowledge_breach($1, 'Client called, wrong turn')`, [l.alert_breach_id]);
    expect((await live()).alert_breach_id).toBeNull();
  });

  test('acknowledging while still outside keeps the badge until the vehicle returns', async () => {
    await ingest(OUTSIDE, 400);
    expect(await ingest(OUTSIDE, 470)).toBe('breach_opened');
    const id = (await live()).alert_breach_id;
    await asUser(db, owner);
    await db.query('select acknowledge_breach($1)', [id]);
    expect((await live()).alert_breach_id).toBe(id);
    await ingest(INSIDE, 500);
    expect((await live()).alert_breach_id).toBeNull();
    expect(await notifications()).toHaveLength(4); // a second exit alerts again
  });

  test('positions are history for the owner only', async () => {
    await asUser(db, owner);
    expect((await all(db, 'select id from positions where vehicle_id = $1', [vehicle])).length).toBeGreaterThan(5);
  });
});

describe('audit log', () => {
  test('records who did what, with system actor for breaches', async () => {
    await asUser(db, owner);
    const pay = await one(db, `select actor_id, actor_kind from audit_log where entity = 'payments' and action = 'insert' limit 1`);
    expect(pay).toEqual({ actor_id: staff, actor_kind: 'user' });
    const breach = await one(db, `select actor_kind from audit_log where entity = 'breaches' and action = 'insert' limit 1`);
    expect(breach.actor_kind).toBe('system');
    const ack = await one(db, `select actor_id from audit_log where entity = 'breaches' and action = 'update' and after ->> 'acknowledged_at' is not null limit 1`);
    expect(ack.actor_id).toBe(owner);
  });

  test('is append-only for every role', async () => {
    await asUser(db, owner);
    await expect(db.query(`insert into audit_log (actor_kind, action, entity) values ('user', 'x', 'y')`)).rejects.toThrow(/permission denied/);
    await asSuperuser(db);
    await expect(db.query(`update audit_log set action = 'x'`)).rejects.toThrow(/cannot be changed/);
    await expect(db.query(`delete from audit_log`)).rejects.toThrow(/cannot be changed/);
    await expect(db.query(`truncate audit_log`)).rejects.toThrow(/cannot be truncated/);
  });
});
