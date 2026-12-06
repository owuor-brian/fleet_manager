import { lazy, StrictMode, Suspense, useState, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import './index.css';
import { Layout } from './components/Layout';
import { Loading } from './components/ui';
import { demoMode } from './demo';
import { DemoBoot, DemoChrome } from './demo/DemoChrome';
import { AuthProvider, useAuth } from './lib/auth';
import { supabaseConfigured } from './lib/supabase';
import { AuditPage } from './pages/Audit';
import { AlertsPage } from './pages/Alerts';
import { ClientsPage } from './pages/Clients';
import { DashboardPage } from './pages/Dashboard';
import { HireDetailPage } from './pages/HireDetail';
import { HiresPage } from './pages/Hires';
import { LoginPage, SetPasswordPage } from './pages/Login';
import { NewHirePage } from './pages/NewHire';
import { SettingsPage } from './pages/Settings';
import { VehiclesPage } from './pages/Vehicles';

// Map code (Leaflet, Geoman) is only downloaded by the owner when opened.
const MapPage = lazy(() => import('./pages/Map').then((m) => ({ default: m.MapPage })));
const GeofencePage = lazy(() => import('./pages/Geofence').then((m) => ({ default: m.GeofencePage })));

function OwnerOnly({ children }: { children: ReactNode }) {
  const { isOwner } = useAuth();
  return isOwner ? <Suspense fallback={<Loading />}>{children}</Suspense> : <Navigate to="/" replace />;
}

declare global {
  interface Window {
    __authLinkType: 'invite' | 'recovery' | null;
  }
}

function App() {
  const { loading, session, profile } = useAuth();
  // Set by index.html when the page was opened from an invite or reset link.
  const [needsPassword, setNeedsPassword] = useState(Boolean(window.__authLinkType));
  if (!supabaseConfigured) {
    return (
      <div className="mx-auto max-w-md p-6 text-sm">
        <h1 className="mb-2 text-lg font-semibold">Setup needed</h1>
        <p>Copy <code>.env.example</code> to <code>.env.local</code> and fill in the Supabase URL and anon key.</p>
        <p className="mt-2">To look around without any accounts, run <code>npm run demo</code> instead.</p>
      </div>
    );
  }
  if (loading) return <Loading />;
  if (!session) return <LoginPage />;
  if (needsPassword) return <SetPasswordPage onDone={() => setNeedsPassword(false)} />;
  if (!profile || !profile.active) {
    return (
      <div className="mx-auto max-w-md p-6 text-sm">
        <p>Your account is not active. Ask the owner to enable it.</p>
      </div>
    );
  }
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<DashboardPage />} />
        <Route path="hires" element={<HiresPage />} />
        <Route path="hires/new" element={<NewHirePage />} />
        <Route path="hires/:id" element={<HireDetailPage />} />
        <Route path="vehicles" element={<VehiclesPage />} />
        <Route path="clients" element={<ClientsPage />} />
        <Route path="map" element={<OwnerOnly><MapPage /></OwnerOnly>} />
        <Route path="alerts" element={<OwnerOnly><AlertsPage /></OwnerOnly>} />
        <Route path="geofence" element={<OwnerOnly><GeofencePage /></OwnerOnly>} />
        <Route path="audit" element={<OwnerOnly><AuditPage /></OwnerOnly>} />
        <Route path="settings" element={<OwnerOnly><SettingsPage /></OwnerOnly>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

const app = (
  <AuthProvider>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </AuthProvider>
);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {demoMode ? (
      <DemoBoot>
        {app}
        <DemoChrome />
      </DemoBoot>
    ) : (
      app
    )}
  </StrictMode>,
);
