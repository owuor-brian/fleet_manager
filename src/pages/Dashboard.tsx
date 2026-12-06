import { Link } from 'react-router-dom';
import { summarise, TimeLeft } from '../components/HireTime';
import { Button, Card, Empty, ErrorText, Loading, PageHeader, StateBadge } from '../components/ui';
import { useAuth } from '../lib/auth';
import { formatKes } from '../lib/format';
import { supabase } from '../lib/supabase';
import { normaliseHire, type HireSummary, type VehicleLive } from '../lib/types';
import { useData, useNow } from '../lib/useData';

/** Start of today in Nairobi (UTC+3), as an ISO string. */
function nairobiMidnight(now: Date): string {
  const local = new Date(now.getTime() + 3 * 3600_000);
  local.setUTCHours(0, 0, 0, 0);
  return new Date(local.getTime() - 3 * 3600_000).toISOString();
}

function Stat({ label, value, tone, to }: { label: string; value: number | string; tone?: string; to?: string }) {
  const body = (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className={`num text-2xl font-semibold ${tone ?? 'text-slate-900'}`}>{value}</div>
      <div className="text-sm text-slate-500">{label}</div>
    </div>
  );
  return to ? <Link to={to}>{body}</Link> : body;
}

export function DashboardPage() {
  const { isOwner } = useAuth();
  const now = useNow(30_000);

  const data = useData(async () => {
    const [vehicles, hires, payments, live] = await Promise.all([
      supabase.from('vehicles').select('status').neq('status', 'archived'),
      supabase.from('hire_summary').select('*').is('returned_at', null).order('paid_until'),
      supabase.from('payments').select('amount_minor').gte('received_at', nairobiMidnight(new Date())),
      isOwner
        ? supabase.from('vehicle_live').select('vehicle_id, alert_breach_id, is_stale, gps_device_id')
        : Promise.resolve({ data: [], error: null }),
    ]);
    const error = vehicles.error || hires.error || payments.error || live.error;
    return {
      error,
      data: {
        vehicles: vehicles.data ?? [],
        hires: (hires.data ?? []).map(normaliseHire) as HireSummary[],
        paidToday: (payments.data ?? []).reduce((sum, p) => sum + Number(p.amount_minor), 0),
        live: (live.data ?? []) as Pick<VehicleLive, 'vehicle_id' | 'alert_breach_id' | 'is_stale' | 'gps_device_id'>[],
      },
    };
  }, [isOwner]);

  if (data.loading && !data.data) return <Loading />;
  const d = data.data;
  if (!d) return <ErrorText>{data.error}</ErrorText>;

  const open = d.hires.map((h) => ({ h, s: summarise(h, now) }));
  const count = (state: string) => open.filter((x) => x.s.state === state).length;
  const attention = open.filter((x) => x.s.state !== 'active');
  const alerts = d.live.filter((v) => v.alert_breach_id).length;
  const stale = d.live.filter((v) => v.gps_device_id && v.is_stale).length;

  return (
    <>
      <PageHeader
        title="Today"
        actions={<Link to="/hires/new"><Button>New hire</Button></Link>}
      />
      <ErrorText>{data.error}</ErrorText>
      <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <Stat label="On hire" value={d.vehicles.filter((v) => v.status === 'on_hire').length} to="/hires" />
        <Stat label="Available" value={d.vehicles.filter((v) => v.status === 'available').length} to="/vehicles" />
        <Stat label="Due back" value={count('due_back')} tone={count('due_back') ? 'text-amber-700' : undefined} to="/hires?state=due_back" />
        <Stat label="Overdue" value={count('overdue')} tone={count('overdue') ? 'text-red-700' : undefined} to="/hires?state=overdue" />
        <Stat label="Paid today" value={formatKes(d.paidToday)} />
        {isOwner && <Stat label="Boundary alerts" value={alerts} tone={alerts ? 'text-red-600' : undefined} to="/alerts" />}
      </div>
      {isOwner && stale > 0 && (
        <p className="mb-4 rounded-lg bg-slate-100 px-3 py-2 text-sm text-slate-700">
          {stale} tracker{stale > 1 ? 's have' : ' has'} not reported recently. <Link to="/map" className="underline">See map</Link>
        </p>
      )}
      <Card title="Needs attention">
        {attention.length === 0 ? (
          <Empty>No hires are due back or overdue.</Empty>
        ) : (
          <ul className="divide-y divide-slate-100">
            {attention.map(({ h, s }) => (
              <li key={h.id}>
                <Link to={`/hires/${h.id}`} className="flex items-center justify-between gap-3 py-3 hover:bg-slate-50">
                  <div>
                    <div className="font-medium">{h.plate} · {h.client_name}</div>
                    <div className="text-sm"><TimeLeft s={s} /></div>
                  </div>
                  <StateBadge state={s.state} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
