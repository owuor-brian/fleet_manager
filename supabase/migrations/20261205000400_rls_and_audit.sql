-- Row-level security (FR-R1 to FR-R4) and the append-only audit log (FR-A1 to FR-A4).
-- Staff: clients, hires, payments, vehicles (read). No location data at all.
-- Owner: everything. Hires, breaches and reversals change only through the
-- security-definer functions, which check the role themselves.

alter table public.profiles            enable row level security;
alter table public.app_settings        enable row level security;
alter table public.message_templates   enable row level security;
alter table public.vehicles            enable row level security;
alter table public.vehicle_rates       enable row level security;
alter table public.clients             enable row level security;
alter table public.hires               enable row level security;
alter table public.payments            enable row level security;
alter table public.geofences           enable row level security;
alter table public.positions           enable row level security;
alter table public.vehicle_geo_state   enable row level security;
alter table public.breaches            enable row level security;
alter table public.notifications       enable row level security;
alter table public.push_subscriptions  enable row level security;
alter table public.integration_state   enable row level security;

-- Profiles: everyone sees their own; the owner sees and manages all.
create policy profiles_select on public.profiles for select
  using (id = auth.uid() or public.is_owner());
create policy profiles_owner_update on public.profiles for update
  using (public.is_owner()) with check (public.is_owner());

-- Settings and templates: owner only. Staff get the grace period through hire_summary.
create policy settings_owner_select on public.app_settings for select using (public.is_owner());
create policy settings_owner_update on public.app_settings for update using (public.is_owner()) with check (public.is_owner());
create policy templates_owner_select on public.message_templates for select using (public.is_owner());
create policy templates_owner_update on public.message_templates for update using (public.is_owner()) with check (public.is_owner());

-- Vehicles and rates: everyone reads, only the owner writes (FR-V4).
create policy vehicles_select on public.vehicles for select using (public.is_member());
create policy vehicles_owner_insert on public.vehicles for insert with check (public.is_owner());
create policy vehicles_owner_update on public.vehicles for update using (public.is_owner()) with check (public.is_owner());
create policy rates_select on public.vehicle_rates for select using (public.is_member());
create policy rates_owner_insert on public.vehicle_rates for insert
  with check (public.is_owner() and set_by = auth.uid());

-- Clients: staff and owner read, create and correct.
create policy clients_select on public.clients for select using (public.is_member());
create policy clients_insert on public.clients for insert with check (public.is_member());
create policy clients_update on public.clients for update using (public.is_member()) with check (public.is_member());

-- Hires: read and create. Closing and settling go through functions.
create policy hires_select on public.hires for select using (public.is_member());
create policy hires_insert on public.hires for insert with check (public.is_member());

-- Payments: read and log ordinary payments. Reversals go through reverse_payment().
create policy payments_select on public.payments for select using (public.is_member());
create policy payments_insert on public.payments for insert
  with check (public.is_member() and reverses_payment_id is null and logged_by = auth.uid());

-- Location data: owner only (FR-G6). Writes come from the service role.
create policy geofences_owner_select on public.geofences for select using (public.is_owner());
create policy positions_owner_select on public.positions for select using (public.is_owner());
create policy geo_state_owner_select on public.vehicle_geo_state for select using (public.is_owner());
create policy breaches_owner_select on public.breaches for select using (public.is_owner());
create policy notifications_owner_select on public.notifications for select using (public.is_owner());

-- Push subscriptions: each user manages their own devices.
create policy push_own_select on public.push_subscriptions for select using (user_id = auth.uid());
create policy push_own_insert on public.push_subscriptions for insert with check (user_id = auth.uid() and public.is_member());
create policy push_own_delete on public.push_subscriptions for delete using (user_id = auth.uid());

-- integration_state: no policies, so only the service role can use it.

-- Functions that must never be called from the browser.
revoke execute on function public.ingest_position(public.gps_provider, text, double precision, double precision, timestamptz, numeric, int, boolean)
  from public, anon, authenticated;
revoke execute on function public.queue_breach_notifications(uuid) from public, anon, authenticated;
revoke execute on function public.purge_old_positions() from public, anon, authenticated;
revoke execute on function public.handle_new_user() from public, anon, authenticated;

-- ---------------------------------------------------------------------------
-- Audit log. Append-only for every role (FR-A2).
-- ---------------------------------------------------------------------------
create table public.audit_log (
  id          bigint generated always as identity primary key,
  at          timestamptz not null default now(),
  actor_id    uuid,
  actor_kind  text not null check (actor_kind in ('user', 'system')),
  action      text not null,
  entity      text not null,
  entity_id   text,
  before      jsonb,
  after       jsonb
);
create index on public.audit_log (at desc);
create index on public.audit_log (entity, entity_id);
create index on public.audit_log (actor_id, at desc);

alter table public.audit_log enable row level security;
create policy audit_owner_select on public.audit_log for select using (public.is_owner());

create trigger audit_log_append_only before update or delete on public.audit_log
  for each row execute function public.forbid_change();
create or replace function public.forbid_truncate()
returns trigger language plpgsql as $$ begin raise exception 'audit_log cannot be truncated'; end $$;
create trigger audit_log_no_truncate before truncate on public.audit_log
  for each statement execute function public.forbid_truncate();

revoke insert, update, delete, truncate on public.audit_log from public, anon, authenticated;

create or replace function public.audit_row()
returns trigger language plpgsql security definer set search_path = public as $$
declare
  v_before jsonb := case when tg_op in ('UPDATE', 'DELETE') then to_jsonb(old) end;
  v_after  jsonb := case when tg_op in ('INSERT', 'UPDATE') then to_jsonb(new) end;
  v_id     text  := coalesce(v_after ->> 'id', v_before ->> 'id', v_after ->> 'vehicle_id');
begin
  -- Geometry is large and unreadable in JSON; keep a short marker instead.
  if tg_table_name = 'geofences' then
    v_before := v_before - 'geom';
    v_after  := v_after - 'geom';
  end if;
  insert into public.audit_log (actor_id, actor_kind, action, entity, entity_id, before, after)
  values (auth.uid(), case when auth.uid() is null then 'system' else 'user' end,
          lower(tg_op), tg_table_name, v_id, v_before, v_after);
  return null;
end $$;

do $$
declare t text;
begin
  foreach t in array array[
    'profiles', 'app_settings', 'message_templates', 'vehicles', 'vehicle_rates',
    'clients', 'hires', 'payments', 'geofences', 'breaches', 'notifications'
  ] loop
    execute format(
      'create trigger audit_%1$s after insert or update or delete on public.%1$I
         for each row execute function public.audit_row()', t);
  end loop;
end $$;
