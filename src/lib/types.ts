import type { HireState } from './hireTime';

export type Role = 'owner' | 'staff';
export type VehicleStatus = 'available' | 'on_hire' | 'maintenance' | 'archived';
export type PaymentMethod = 'mpesa' | 'airtel_money' | 'bank_transfer';
export type GpsProvider = 'protrack' | 'gpsgo';

export interface Profile {
  id: string;
  full_name: string;
  phone: string | null;
  role: Role;
  active: boolean;
  created_at: string;
}

export interface Vehicle {
  id: string;
  plate: string;
  make: string;
  model: string;
  colour: string | null;
  year: number | null;
  status: VehicleStatus;
  gps_provider: GpsProvider | null;
  gps_device_id: string | null;
  notes: string | null;
}

export interface VehicleRate {
  id: string;
  vehicle_id: string;
  daily_rate_minor: number;
  effective_from: string;
  set_by: string | null;
}

export interface Client {
  id: string;
  full_name: string;
  phone: string;
  national_id: string | null;
  licence_number: string | null;
  notes: string | null;
  created_at: string;
}

export interface HireSummary {
  id: string;
  vehicle_id: string;
  client_id: string;
  start_at: string;
  daily_rate_minor: number;
  returned_at: string | null;
  days_charged: number | null;
  settled_at: string | null;
  settlement_note: string | null;
  notes: string | null;
  plate: string;
  make: string;
  model: string;
  client_name: string;
  client_phone: string;
  total_paid_minor: number;
  last_payment_at: string | null;
  paid_days: number;
  paid_until: string;
  credit_minor: number;
  grace_minutes: number;
  state: HireState;
  days_charged_so_far: number;
  balance_minor: number;
}

export interface Payment {
  id: string;
  hire_id: string;
  amount_minor: number;
  method: PaymentMethod;
  reference: string;
  received_at: string;
  logged_by: string | null;
  logged_at: string;
  reverses_payment_id: string | null;
  reason: string | null;
}

export interface VehicleLive {
  vehicle_id: string;
  plate: string;
  make: string;
  model: string;
  status: VehicleStatus;
  gps_provider: GpsProvider | null;
  gps_device_id: string | null;
  lat: number | null;
  lon: number | null;
  recorded_at: string | null;
  speed_kph: number | null;
  ignition: boolean | null;
  geo_state: 'unknown' | 'inside' | 'outside' | null;
  is_stale: boolean;
  alert_breach_id: string | null;
  alert_opened_at: string | null;
  alert_closed_at: string | null;
  client_name: string | null;
  client_phone: string | null;
  hire_state: HireState | null;
  paid_until: string | null;
}

export interface Breach {
  id: string;
  vehicle_id: string;
  hire_id: string | null;
  opened_at: string;
  exit_lat: number;
  exit_lon: number;
  closed_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  ack_note: string | null;
}

export interface AuditRow {
  id: number;
  at: string;
  actor_id: string | null;
  actor_kind: 'user' | 'system';
  action: string;
  entity: string;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
}

/** HireSummary numeric columns arrive as strings for bigint; normalise them. */
export function normaliseHire(h: any): HireSummary {
  return {
    ...h,
    daily_rate_minor: Number(h.daily_rate_minor),
    total_paid_minor: Number(h.total_paid_minor),
    credit_minor: Number(h.credit_minor),
    balance_minor: Number(h.balance_minor),
  };
}
