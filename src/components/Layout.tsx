import { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from '../lib/auth';
import { supabase } from '../lib/supabase';

interface NavItem {
  to: string;
  label: string;
  ownerOnly?: boolean;
}

const NAV: NavItem[] = [
  { to: '/', label: 'Home' },
  { to: '/hires', label: 'Hires' },
  { to: '/vehicles', label: 'Vehicles' },
  { to: '/clients', label: 'Clients' },
  { to: '/map', label: 'Map', ownerOnly: true },
  { to: '/alerts', label: 'Alerts', ownerOnly: true },
  { to: '/geofence', label: 'Boundary', ownerOnly: true },
  { to: '/audit', label: 'Audit log', ownerOnly: true },
  { to: '/settings', label: 'Settings', ownerOnly: true },
];

/** Count of vehicles showing a red badge, kept live for the owner. */
function useAlertCount(enabled: boolean) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const load = () =>
      supabase
        .from('vehicle_live')
        .select('vehicle_id', { count: 'exact', head: true })
        .not('alert_breach_id', 'is', null)
        .then(({ count }) => setCount(count ?? 0));
    load();
    const ch = supabase
      .channel('layout-breaches')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'breaches' }, load)
      .subscribe();
    return () => {
      supabase.removeChannel(ch);
    };
  }, [enabled]);
  return count;
}

export function Layout() {
  const { profile, isOwner, signOut } = useAuth();
  const [online, setOnline] = useState(navigator.onLine);
  const alerts = useAlertCount(isOwner);

  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener('online', on);
    window.addEventListener('offline', off);
    return () => {
      window.removeEventListener('online', on);
      window.removeEventListener('offline', off);
    };
  }, []);

  const items = NAV.filter((n) => !n.ownerOnly || isOwner);
  const link = ({ isActive }: { isActive: boolean }) =>
    `relative whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium ${isActive ? 'bg-white/15 text-white' : 'text-slate-300 hover:text-white'}`;

  return (
    <div className="min-h-dvh bg-slate-50">
      <header className="sticky top-0 z-[900] bg-slate-900 pt-[env(safe-area-inset-top)] text-white shadow">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-2">
          <span className="font-semibold">Fleet Manager</span>
          <div className="flex items-center gap-3 text-sm">
            <span className="hidden text-slate-300 sm:inline">
              {profile?.full_name || 'Signed in'} · {isOwner ? 'Owner' : 'Staff'}
            </span>
            <button onClick={signOut} className="rounded-lg px-2 py-1 text-slate-300 hover:bg-white/10 hover:text-white">
              Sign out
            </button>
          </div>
        </div>
        <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-3 pb-2" aria-label="Main">
          {items.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === '/'} className={link}>
              {n.label}
              {n.to === '/alerts' && alerts > 0 && (
                <span className="ml-1.5 rounded-full bg-red-600 px-1.5 py-0.5 text-xs font-bold text-white">{alerts}</span>
              )}
            </NavLink>
          ))}
        </nav>
      </header>
      {!online && (
        <div className="bg-amber-100 px-4 py-2 text-center text-sm text-amber-900">
          You are offline. You can view saved lists, but changes need a connection.
        </div>
      )}
      <main className="mx-auto max-w-6xl px-4 py-5 pb-[calc(env(safe-area-inset-bottom)+1.5rem)]">
        <Outlet />
      </main>
    </div>
  );
}
