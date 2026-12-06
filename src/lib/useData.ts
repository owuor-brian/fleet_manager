import { useCallback, useEffect, useRef, useState } from 'react';
import { friendlyError } from './supabase';

/** Minimal data loader: runs `load`, exposes data, error and reload. */
export function useData<T>(load: () => PromiseLike<{ data: T | null; error: any }>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const loadRef = useRef(load);
  loadRef.current = load;

  const reload = useCallback(async () => {
    setLoading(true);
    const res = await loadRef.current();
    setError(res.error ? friendlyError(res.error) : '');
    if (!res.error) setData(res.data);
    setLoading(false);
  }, []);

  useEffect(() => {
    reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload, setData };
}

/** Re-render every `ms` so countdowns stay live. */
export function useNow(ms = 30_000): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}
