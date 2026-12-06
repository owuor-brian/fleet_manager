// The demo runs the app's own queries against PGlite. These tests seed a
// database the way the browser does and replay the queries the pages make.
import { beforeAll, describe, expect, test } from 'vitest';
import { DemoBackend, parseSelect, type ChangeEvent } from '../src/demo/client';
import { DEMO_OWNER_EMAIL, DEMO_STAFF_EMAIL } from '../src/demo/accounts';
import { DEMO_EXTRAS_SQL, DEMO_VEHICLES, seedDemo } from '../src/demo/seed';
import { simulatorTick } from '../src/demo/simulator';
import { createTestDb, type Db } from './db/harness';

let db: Db;
let owner: DemoBackend;
let staff: DemoBackend;

beforeAll(async () => {
  db = await createTestDb();
  await db.exec(DEMO_EXTRAS_SQL);
  await seedDemo(db);
  await db.exec('reset role');
  owner = new DemoBackend(async () => db);
  staff = new DemoBackend(async () => db);
  expect((await owner.auth.signInWithPassword({ email: DEMO_OWNER_EMAIL, password: 'x' })).error).toBeNull();
  expect((await staff.auth.signInWithPassword({ email: DEMO_STAFF_EMAIL, password: 'x' })).error).toBeNull();
});

describe('select parsing', () => {
  test('columns, star and nested embeds', () => {
    expect(parseSelect('id, vehicles(plate, make), hires(clients(full_name))')).toEqual([
      { kind: 'col', name: 'id', alias: undefined },
      { kind: 'embed', rel: 'vehicles', alias: undefined, items: [
        { kind: 'col', name: 'plate', alias: undefined }, { kind: 'col', name: 'make', alias: undefined }] },
      { kind: 'embed', rel: 'hires', alias: undefined, items: [
        { kind: 'embed', rel: 'clients', alias: undefined, items: [{ kind: 'col', name: 'full_name', alias: undefined }] }] },
    ]);
  });
});

describe('seeded demo data', () => {
  test('hires cover every state', async () => {
    const { data, error } = await staff.from('hire_summary').select('*').is('returned_at', null).order('paid_until');
    expect(error).toBeNull();
    const states = new Set((data as { state: string }[]).map((h) => h.state));
    expect(states).toEqual(new Set(['active', 'due_back', 'overdue']));
    expect(data).toHaveLength(5);
    const overdue = (data as { plate: string; credit_minor: number }[]).find((h) => h.plate === 'KCD 333C')!;
    expect(overdue.credit_minor).toBe(200_000);
  });

  test('the returned hire is settled with 3 days charged', async () => {
    const { data, error } = await staff.from('hire_summary').select('*').not('returned_at', 'is', null).single();
    expect(error).toBeNull();
    expect(data).toMatchObject({ plate: 'KCF 666F', days_charged: 3 });
    expect(data.settled_at).not.toBeNull();
  });

  test('vehicles and their latest rates', async () => {
    const { data } = await staff.from('vehicles').select('*').order('plate');
    expect(data).toHaveLength(DEMO_VEHICLES.length);
    const rates = await staff.from('vehicle_rates').select('vehicle_id, daily_rate_minor, effective_from')
      .lte('effective_from', new Date().toISOString()).order('effective_from', { ascending: false });
    expect(rates.error).toBeNull();
    expect(rates.data).toHaveLength(DEMO_VEHICLES.length);
  });
});

describe('queries the pages make', () => {
  test('owner map: live positions, a stale tracker and the red badge', async () => {
    const { data, error } = await owner.from('vehicle_live').select('*').order('plate');
    expect(error).toBeNull();
    const byPlate = new Map((data as { plate: string; is_stale: boolean; alert_breach_id: string | null }[]).map((v) => [v.plate, v]));
    expect(byPlate.get('KBZ 555E')!.is_stale).toBe(true);
    expect(byPlate.get('KCD 333C')!.alert_breach_id).not.toBeNull();
    const count = await owner.from('vehicle_live').select('vehicle_id', { count: 'exact', head: true }).not('alert_breach_id', 'is', null);
    expect(count.count).toBe(1);
    expect(count.data).toBeNull();
  });

  test('staff see no locations', async () => {
    const { data } = await staff.from('vehicle_live').select('*');
    expect((data as { lat: number | null }[]).every((v) => v.lat === null)).toBe(true);
    const positions = await staff.from('positions').select('*');
    expect(positions.data ?? []).toHaveLength(0);
  });

  test('alerts page embeds vehicles, clients and notifications', async () => {
    const { data, error } = await owner
      .from('breaches')
      .select('id, opened_at, closed_at, acknowledged_at, ack_note, exit_lat, exit_lon, vehicles(plate, make, model), hires(clients(full_name, phone)), notifications(kind, channel, status, last_error)')
      .order('opened_at', { ascending: false })
      .limit(100)
      .or('closed_at.is.null,acknowledged_at.is.null');
    expect(error).toBeNull();
    expect(data).toHaveLength(1);
    const b = data[0];
    expect(b.vehicles.plate).toBe('KCD 333C');
    expect(b.hires.clients.full_name).toBe('Samuel Mwangi');
    expect(b.notifications.map((n: { kind: string }) => n.kind).sort()).toEqual(['breach_client', 'breach_owner']);
    expect(b.notifications.every((n: { status: string }) => n.status === 'delivered')).toBe(true);

    const ack = await owner.rpc('acknowledge_breach', { p_breach: b.id, p_note: 'Called the client' });
    expect(ack.error).toBeNull();
    const after = await owner.from('breaches').select('id').or('closed_at.is.null,acknowledged_at.is.null');
    expect(after.data).toHaveLength(0);
  });

  test('staff log a payment; duplicates and owner-only actions are refused', async () => {
    const hire = await staff.from('hire_summary').select('id, vehicle_id').eq('plate', 'KDA 101A').single();
    const row = { hire_id: hire.data.id, amount_minor: 450_000, method: 'mpesa', reference: 'TQA1B2C3D4', received_at: new Date().toISOString() };
    const ok = await staff.from('payments').insert(row);
    expect(ok.error).toBeNull();
    const dup = await staff.from('payments').insert(row);
    expect(dup.error?.message).toMatch(/payments_unique_reference/);

    const rate = await staff.from('vehicle_rates').insert({ vehicle_id: hire.data.vehicle_id, daily_rate_minor: 100 });
    expect(rate.error?.message).toMatch(/row-level security/);
    expect(rate.error).not.toBeNull();
    const reverse = await staff.rpc('reverse_payment', { p_payment: hire.data.id, p_reason: 'x' });
    expect(reverse.error?.message).toMatch(/Only the owner/);
  });

  test('insert with select().single() and update with eq', async () => {
    const created = await staff.from('clients').insert({ full_name: 'Test Client', phone: '+254799000111' }).select().single();
    expect(created.error).toBeNull();
    expect(created.data.full_name).toBe('Test Client');
    const updated = await staff.from('clients').update({ notes: 'VIP' }).eq('id', created.data.id).select().single();
    expect(updated.data.notes).toBe('VIP');
    const bad = await staff.from('clients').insert({ full_name: 'X', phone: '0712' });
    expect(bad.error?.message).toMatch(/clients_phone_check/);
  });

  test('settings: owner can read and change them, staff cannot read them', async () => {
    expect((await staff.from('app_settings').select('*').maybeSingle()).data).toBeNull();
    const s = await owner.from('app_settings').select('*').maybeSingle();
    expect(s.data.company_name).toBe('Demo Car Hire');
    const u = await owner.from('app_settings').update({ stale_after_minutes: 15 }).eq('id', true);
    expect(u.error).toBeNull();
  });

  test('geofence round-trips as GeoJSON', async () => {
    const { data } = await owner.from('active_geofence').select('*').maybeSingle();
    expect(data.geojson.type).toBe('MultiPolygon');
    const set = await owner.rpc('set_geofence', { p_name: 'Nairobi', p_geojson: data.geojson });
    expect(set.error).toBeNull();
    expect(typeof set.data).toBe('string');
  });

  test('audit log has entries for people and system', async () => {
    const { data, error } = await owner.from('audit_log').select('*').order('at', { ascending: false }).range(0, 49);
    expect(error).toBeNull();
    expect(data.length).toBeGreaterThan(10);
    const sys = await owner.from('audit_log').select('*').eq('actor_kind', 'system').limit(5);
    expect(sys.data.length).toBeGreaterThan(0);
  });

  test('owner invites a staff member, who can then sign in', async () => {
    const res = await owner.functions.invoke('admin-users', { body: { email: 'new@demo.test', full_name: 'New Person', role: 'staff', phone: null } });
    expect(res.data).toMatchObject({ ok: true });
    const again = await owner.functions.invoke('admin-users', { body: { email: 'new@demo.test', role: 'staff' } });
    expect(again.data.error).toMatch(/already/);
    const byStaff = await staff.functions.invoke('admin-users', { body: { email: 'x@demo.test', role: 'owner' } });
    expect(byStaff.data.error).toMatch(/Only the owner/);
    const someone = new DemoBackend(async () => db);
    expect((await someone.auth.signInWithPassword({ email: 'new@demo.test', password: 'a' })).error).toBeNull();
  });
});

describe('simulator', () => {
  test('KDA 101A leaves the boundary: one breach, one owner alert, one client warning, live events', async () => {
    const events: ChangeEvent[] = [];
    const ch = owner
      .channel('t')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'breaches' }, (p) => events.push(p as unknown as ChangeEvent))
      .subscribe();
    await owner.db(); // starts listening

    const start = Date.now();
    const messages = [];
    // Walk one full 8-minute loop in 5-second steps.
    for (let s = 0; s <= 480; s += 5) messages.push(...(await simulatorTick(db, s, start + s * 1000, s === 0)));

    expect(messages.map((m) => m.kind).sort()).toEqual(['breach_client', 'breach_owner']);
    expect(messages.find((m) => m.kind === 'breach_client')!.recipient).toBe('+254712000101');
    const { data } = await owner.from('breaches').select('closed_at, vehicles(plate)').order('opened_at', { ascending: false }).limit(1).single();
    expect(data.vehicles.plate).toBe('KDA 101A');
    expect(data.closed_at).not.toBeNull(); // came back inside
    await new Promise((r) => setTimeout(r, 50));
    expect(events.length).toBeGreaterThanOrEqual(2); // opened, then closed
    await owner.removeChannel(ch);
  });
});
