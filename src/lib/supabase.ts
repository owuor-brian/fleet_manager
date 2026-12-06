import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import { demoBackend, demoMode } from '../demo';

const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const anonKey = import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined;

export const supabaseConfigured = demoMode || Boolean(url && anonKey);

// In demo mode the same calls run against a database inside the browser.
export const supabase: SupabaseClient = demoBackend
  ? (demoBackend as unknown as SupabaseClient)
  : createClient(url ?? 'http://localhost:54321', anonKey ?? 'missing-anon-key', {
      auth: { persistSession: true, autoRefreshToken: true },
    });

/** Turns a Supabase/Postgres error into a sentence for the screen. */
export function friendlyError(error: { message?: string; code?: string } | null | undefined): string {
  if (!error) return '';
  const m = error.message ?? 'Something went wrong';
  if (/payments_unique_reference/.test(m)) return 'This payment reference has already been logged.';
  if (/hires_one_open_per_vehicle|not available for hire/.test(m)) return 'This vehicle is already on hire or not available.';
  if (/row-level security|permission denied/.test(m)) return 'You do not have permission to do that.';
  if (/payments_check1|check constraint "payments_check1"/.test(m)) return 'M-Pesa codes are 10 letters and digits, e.g. QGH7K2LM9P.';
  if (/clients_phone_check/.test(m)) return 'Phone must be a Kenyan mobile number.';
  if (/vehicles_plate_key/.test(m)) return 'A vehicle with this plate already exists.';
  if (/vehicles_gps_device_id_key/.test(m)) return 'This tracker is already linked to another vehicle.';
  if (/Failed to fetch|NetworkError/.test(m)) return 'No connection. Check your internet and try again.';
  return m;
}
