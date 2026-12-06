import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { summarise, TimeLeft } from '../components/HireTime';
import { Button, Card, Empty, ErrorText, Input, Loading, PageHeader, StateBadge } from '../components/ui';
import { formatKes, formatNairobi } from '../lib/format';
import { supabase } from '../lib/supabase';
import { normaliseHire, type HireSummary } from '../lib/types';
import { useData, useNow } from '../lib/useData';

const TABS = [
  { key: 'open', label: 'Open' },
  { key: 'due_back', label: 'Due back' },
  { key: 'overdue', label: 'Overdue' },
  { key: 'returned', label: 'Returned' },
] as const;

export function HiresPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get('state') ?? 'open';
  const [search, setSearch] = useState('');
  const now = useNow(30_000);

  const { data, error, loading } = useData(async () => {
    let q = supabase.from('hire_summary').select('*');
    q = tab === 'returned'
      ? q.not('returned_at', 'is', null).order('returned_at', { ascending: false }).limit(100)
      : q.is('returned_at', null).order('paid_until');
    const res = await q;
    return { data: (res.data ?? []).map(normaliseHire) as HireSummary[], error: res.error };
  }, [tab]);

  const rows = useMemo(() => {
    const term = search.trim().toLowerCase();
    return (data ?? [])
      .map((h) => ({ h, s: summarise(h, now) }))
      .filter(({ s }) => tab === 'open' || tab === 'returned' || s.state === tab)
      .filter(({ h }) => !term || `${h.plate} ${h.client_name} ${h.client_phone}`.toLowerCase().includes(term));
  }, [data, search, tab, now]);

  return (
    <>
      <PageHeader title="Hires" actions={<Link to="/hires/new"><Button>New hire</Button></Link>} />
      <div className="mb-3 flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setParams(t.key === 'open' ? {} : { state: t.key })}
            className={`rounded-full px-3 py-1.5 text-sm font-medium ${tab === t.key ? 'bg-slate-900 text-white' : 'bg-white text-slate-700 ring-1 ring-slate-200'}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <Input placeholder="Search plate, client or phone" value={search} onChange={(e) => setSearch(e.target.value)} className="mb-3" />
      <ErrorText>{error}</ErrorText>
      <Card>
        {loading && !data ? <Loading /> : rows.length === 0 ? <Empty>No hires here.</Empty> : (
          <ul className="divide-y divide-slate-100">
            {rows.map(({ h, s }) => (
              <li key={h.id}>
                <Link to={`/hires/${h.id}`} className="flex items-center justify-between gap-3 py-3 hover:bg-slate-50">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{h.plate} · {h.client_name}</div>
                    <div className="text-sm text-slate-600">
                      {s.state === 'returned'
                        ? <>Returned {formatNairobi(h.returned_at)} · {h.days_charged} day{h.days_charged === 1 ? '' : 's'}</>
                        : <TimeLeft s={s} />}
                    </div>
                  </div>
                  <div className="flex shrink-0 flex-col items-end gap-1">
                    <StateBadge state={s.state} />
                    {s.balanceMinor > 0 && s.state !== 'active' && (
                      <span className="num text-xs text-red-700">{formatKes(s.balanceMinor)} owed</span>
                    )}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
