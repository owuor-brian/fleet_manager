import { useEffect, useState, type ReactNode } from 'react';
import { bootDemo, resetDemo } from '.';
import type { DemoMessage } from './simulator';

/** Holds the app back until the in-browser database is ready. */
export function DemoBoot({ children }: { children: ReactNode }) {
  const [step, setStep] = useState('Loading the demo…');
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    bootDemo(setStep).then(() => setReady(true), (e: Error) => setError(e.message));
  }, []);

  if (ready) return <>{children}</>;
  return (
    <div className="flex min-h-dvh items-center justify-center bg-slate-900 px-4 text-white">
      <div className="max-w-sm text-center">
        <h1 className="text-xl font-semibold">Fleet Manager demo</h1>
        {error ? (
          <>
            <p className="mt-3 text-sm text-red-300">The demo could not start: {error}</p>
            <button onClick={() => void resetDemo()} className="mt-4 rounded-lg bg-white px-4 py-2 text-sm font-medium text-slate-900">
              Start again with fresh data
            </button>
          </>
        ) : (
          <>
            <p className="mt-3 text-sm text-slate-300">{step}</p>
            <p className="mt-2 text-xs text-slate-400">The first visit sets up a database inside this browser. It takes a few seconds.</p>
          </>
        )}
      </div>
    </div>
  );
}

interface Toast extends DemoMessage {
  id: number;
}

const WHO: Record<string, string> = { breach_owner: 'Alert to owner', breach_client: 'Warning to client' };

/** Demo badge with a reset button, and the messages the app would have sent. */
export function DemoChrome() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    let next = 1;
    const onMessage = (e: Event) => {
      const t = { ...(e as CustomEvent<DemoMessage>).detail, id: next++ };
      setToasts((prev) => [...prev, t]);
      setTimeout(() => setToasts((prev) => prev.filter((x) => x.id !== t.id)), 20_000);
    };
    window.addEventListener('demo-message', onMessage);
    return () => window.removeEventListener('demo-message', onMessage);
  }, []);

  return (
    <div className="pointer-events-none fixed inset-x-0 bottom-0 z-[1100] flex flex-col items-end gap-2 p-3 pb-[calc(env(safe-area-inset-bottom)+0.75rem)]">
      {toasts.map((t) => (
        <div key={t.id} className="pointer-events-auto w-full max-w-sm rounded-xl bg-slate-900 p-3 text-sm text-white shadow-lg">
          <div className="mb-1 flex items-center justify-between gap-2 text-xs text-slate-300">
            <span>
              {WHO[t.kind] ?? t.kind} by {t.channel === 'sms' ? `SMS to ${t.recipient}` : 'push'} (demo, not really sent)
            </span>
            <button onClick={() => setToasts((p) => p.filter((x) => x.id !== t.id))} className="text-slate-400 hover:text-white" aria-label="Close">
              ✕
            </button>
          </div>
          <p>{t.body}</p>
        </div>
      ))}
      <div className="pointer-events-auto flex items-center gap-2 rounded-full bg-amber-400 px-3 py-1.5 text-xs font-semibold text-amber-950 shadow">
        <span>Demo: sample data, nothing is sent</span>
        {confirming ? (
          <>
            <button onClick={() => void resetDemo()} className="rounded-full bg-amber-950 px-2 py-0.5 text-amber-50">Reset all data</button>
            <button onClick={() => setConfirming(false)} className="underline">Keep</button>
          </>
        ) : (
          <button onClick={() => setConfirming(true)} className="underline">Reset</button>
        )}
      </div>
    </div>
  );
}
