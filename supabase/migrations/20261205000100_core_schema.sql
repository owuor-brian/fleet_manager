-- Core schema: people, vehicles, rates, clients, hires, payments.
-- Money is stored in KES cents (bigint). Times are timestamptz (UTC).
-- Business rules live in the database so no client can bypass them.

create extension if not exists postgis with schema extensions;

create type public.app_role as enum ('owner', 'staff');
create type public.vehicle_status as enum ('available', 'on_hire', 'maintenance', 'archived');
create type public.gps_provider as enum ('protrack', 'gpsgo');
create type public.payment_method as enum ('mpesa', 'airtel_money', 'bank_transfer');

-- ---------------------------------------------------------------------------
-- Profiles (one per auth user). Role comes from app_metadata set by the
-- admin-users function, never from anything the user can edit.
-- ---------------------------------------------------------------------------
create table public.profiles (
  id          uuid primary key references auth.users (id) on delete cascade,
  full_name   text not null default '',
  phone       text check (phone is null or phone ~ '^\+254[17][0-9]{8}$'),
  role        public.app_role not null default 'staff',
  active      boolean not null default true,
  created_at  timestamptz not null default now()
);

create or replace function public.handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, full_name, role)
  values (
    new.id,
    coalesce(new.raw_user_meta_data ->> 'full_name', ''),
    coalesce((new.raw_app_meta_data ->> 'role')::public.app_role, 'staff')
  );
  return new;
end $$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

create or replace function public.is_member()
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.profiles where id = auth.uid() and active);
$$;

create or replace function public.is_owner()
returns boolean language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.profiles where id = auth.uid() and active and role = 'owner');
$$;

-- Never leave the business without an active owner.
create or replace function public.keep_one_owner()
returns trigger language plpgsql as $$
begin
  if not exists (select 1 from public.profiles where role = 'owner' and active) then
    raise exception 'At least one active owner is required';
  end if;
  return null;
end $$;

create constraint trigger profiles_keep_one_owner
  after update or delete on public.profiles
  deferrable initially deferred
  for each row execute function public.keep_one_owner();

-- ---------------------------------------------------------------------------
-- App settings (single row) and message templates.
-- ---------------------------------------------------------------------------
create table public.app_settings (
  id                       boolean primary key default true check (id),
  company_name             text not null default 'Fleet',
  stale_after_minutes      int  not null default 10 check (stale_after_minutes > 0),
  location_retention_days  int  not null default 90 check (location_retention_days >= 7),
  breach_min_points        int  not null default 2 check (breach_min_points >= 1),
  breach_min_seconds       int  not null default 60 check (breach_min_seconds >= 0),
  return_grace_minutes     int  not null default 120 check (return_grace_minutes >= 0)
);
insert into public.app_settings default values;

create table public.message_templates (
  key         text primary key,
  description text not null,
  body        text not null check (length(body) between 1 and 480)
);
insert into public.message_templates (key, description, body) values
  ('breach_owner',  'Owner alert when a vehicle leaves the city boundary',
   'ALERT: {{plate}} has left the Nairobi boundary at {{time}}. Client: {{client_name}} {{client_phone}}.'),
  ('breach_client', 'Automatic warning to the client when their vehicle leaves the city boundary',
   'Dear {{client_name}}, vehicle {{plate}} has left the permitted area. Please return within the Nairobi boundary immediately. {{company_name}}');

-- ---------------------------------------------------------------------------
-- Vehicles and per-vehicle rates
-- ---------------------------------------------------------------------------
create table public.vehicles (
  id             uuid primary key default gen_random_uuid(),
  plate          text not null unique check (plate = upper(trim(plate)) and length(plate) between 3 and 12),
  make           text not null,
  model          text not null,
  colour         text,
  year           int check (year between 1980 and 2100),
  status         public.vehicle_status not null default 'available',
  gps_provider   public.gps_provider,
  gps_device_id  text unique,
  notes          text,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  check ((gps_provider is null) = (gps_device_id is null))
);

create table public.vehicle_rates (
  id                uuid primary key default gen_random_uuid(),
  vehicle_id        uuid not null references public.vehicles (id),
  daily_rate_minor  bigint not null check (daily_rate_minor > 0),
  effective_from    timestamptz not null default now(),
  set_by            uuid default auth.uid() references public.profiles (id),
  created_at        timestamptz not null default now()
);
create index on public.vehicle_rates (vehicle_id, effective_from desc);

create or replace function public.current_daily_rate(p_vehicle uuid)
returns bigint language sql stable as $$
  select daily_rate_minor from public.vehicle_rates
  where vehicle_id = p_vehicle and effective_from <= now()
  order by effective_from desc, created_at desc limit 1;
$$;

-- ---------------------------------------------------------------------------
-- Clients
-- ---------------------------------------------------------------------------
create table public.clients (
  id              uuid primary key default gen_random_uuid(),
  full_name       text not null check (length(trim(full_name)) > 0),
  phone           text not null check (phone ~ '^\+254[17][0-9]{8}$'),
  national_id     text,
  licence_number  text,
  notes           text,
  created_by      uuid default auth.uid() references public.profiles (id),
  created_at      timestamptz not null default now()
);
create index on public.clients (lower(full_name));

-- ---------------------------------------------------------------------------
-- Hires. Rate is copied from the vehicle at creation (FR-H2) and cannot be
-- supplied by the caller. One open hire per vehicle (FR-H3).
-- ---------------------------------------------------------------------------
create table public.hires (
  id                uuid primary key default gen_random_uuid(),
  vehicle_id        uuid not null references public.vehicles (id),
  client_id         uuid not null references public.clients (id),
  start_at          timestamptz not null default now(),
  daily_rate_minor  bigint not null check (daily_rate_minor > 0),
  returned_at       timestamptz,
  days_charged      int check (days_charged >= 1),
  settled_at        timestamptz,
  settled_by        uuid references public.profiles (id),
  settlement_note   text,
  notes             text,
  created_by        uuid default auth.uid() references public.profiles (id),
  created_at        timestamptz not null default now(),
  check (returned_at is null or returned_at > start_at),
  check ((returned_at is null) = (days_charged is null))
);
create unique index hires_one_open_per_vehicle on public.hires (vehicle_id) where returned_at is null;
create index on public.hires (client_id);

create or replace function public.hires_before_insert()
returns trigger language plpgsql security definer set search_path = public as $$
declare v_status public.vehicle_status;
begin
  select status into v_status from public.vehicles where id = new.vehicle_id for update;
  if v_status is distinct from 'available' then
    raise exception 'Vehicle is not available for hire (status: %)', coalesce(v_status::text, 'missing');
  end if;
  new.daily_rate_minor := public.current_daily_rate(new.vehicle_id);
  if new.daily_rate_minor is null then
    raise exception 'Vehicle has no daily rate set';
  end if;
  if new.start_at > now() + interval '5 minutes' then
    raise exception 'Hire start cannot be in the future';
  end if;
  new.returned_at := null;
  new.days_charged := null;
  new.settled_at := null;
  new.settled_by := null;
  new.created_by := auth.uid();
  return new;
end $$;

create trigger hires_before_insert before insert on public.hires
  for each row execute function public.hires_before_insert();

create or replace function public.hires_after_insert()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  update public.vehicles set status = 'on_hire', updated_at = now() where id = new.vehicle_id;
  return null;
end $$;

create trigger hires_after_insert after insert on public.hires
  for each row execute function public.hires_after_insert();

-- ---------------------------------------------------------------------------
-- Payments. Append-only. Duplicate (method, reference) blocked (FR-P2).
-- Reversals are negative rows pointing at the original (FR-P6).
-- ---------------------------------------------------------------------------
create table public.payments (
  id                   uuid primary key default gen_random_uuid(),
  hire_id              uuid not null references public.hires (id),
  amount_minor         bigint not null,
  method               public.payment_method not null,
  reference            text not null,
  received_at          timestamptz not null default now(),
  logged_by            uuid default auth.uid() references public.profiles (id),
  logged_at            timestamptz not null default now(),
  reverses_payment_id  uuid unique references public.payments (id),
  reason               text,
  check (
    (reverses_payment_id is null and amount_minor > 0)
    or (reverses_payment_id is not null and amount_minor < 0 and length(trim(coalesce(reason, ''))) > 0)
  ),
  check (
    method <> 'mpesa' or reverses_payment_id is not null or reference ~ '^[A-Z0-9]{10}$'
  )
);
create unique index payments_unique_reference on public.payments (method, reference)
  where reverses_payment_id is null;
create index on public.payments (hire_id);

create or replace function public.payments_normalise()
returns trigger language plpgsql as $$
begin
  new.reference := upper(regexp_replace(trim(new.reference), '\s+', '', 'g'));
  if length(new.reference) = 0 then
    raise exception 'Payment reference is required';
  end if;
  if new.received_at > now() + interval '5 minutes' then
    raise exception 'Payment date cannot be in the future';
  end if;
  return new;
end $$;

create trigger payments_normalise before insert on public.payments
  for each row execute function public.payments_normalise();

create or replace function public.forbid_change()
returns trigger language plpgsql as $$
begin
  raise exception '% rows cannot be changed or deleted', tg_table_name;
end $$;

create trigger payments_append_only before update or delete on public.payments
  for each row execute function public.forbid_change();
