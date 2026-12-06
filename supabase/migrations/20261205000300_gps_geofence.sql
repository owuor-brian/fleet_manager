-- GPS positions, live state, city geofence, breaches and outgoing notifications.
-- Positions arrive through the gps-ingest edge function, which calls
-- ingest_position() with the service role. Nothing else may write them.

-- ---------------------------------------------------------------------------
-- Geofence (FR-F1). One active version at a time; old versions are kept.
-- ---------------------------------------------------------------------------
create table public.geofences (
  id          uuid primary key default gen_random_uuid(),
  name        text not null default 'Nairobi',
  geom        extensions.geometry(MultiPolygon, 4326) not null,
  active      boolean not null default false,
  created_by  uuid default auth.uid() references public.profiles (id),
  created_at  timestamptz not null default now()
);
create unique index geofences_one_active on public.geofences (active) where active;

create or replace function public.set_geofence(p_name text, p_geojson jsonb)
returns uuid language plpgsql security definer set search_path = public, extensions as $$
declare g extensions.geometry; v_id uuid;
begin
  if not public.is_owner() then raise exception 'Only the owner can change the geofence'; end if;
  g := ST_SetSRID(ST_GeomFromGeoJSON(p_geojson::text), 4326);
  if GeometryType(g) not in ('POLYGON', 'MULTIPOLYGON') then
    raise exception 'The boundary must be a polygon';
  end if;
  g := ST_Multi(g);
  if not ST_IsValid(g) then
    raise exception 'The boundary is not a valid shape: %', ST_IsValidReason(g);
  end if;
  update public.geofences set active = false where active;
  insert into public.geofences (name, geom, active) values (coalesce(nullif(trim(p_name), ''), 'Nairobi'), g, true)
  returning id into v_id;
  return v_id;
end $$;

create or replace view public.active_geofence with (security_invoker = true) as
select id, name, created_at, ST_AsGeoJSON(geom)::jsonb as geojson
from public.geofences where active;

-- ---------------------------------------------------------------------------
-- Positions and live state
-- ---------------------------------------------------------------------------
create table public.positions (
  id           bigint generated always as identity primary key,
  vehicle_id   uuid not null references public.vehicles (id),
  device_id    text not null,
  recorded_at  timestamptz not null,
  received_at  timestamptz not null default now(),
  geom         extensions.geometry(Point, 4326) not null,
  speed_kph    numeric(6, 1),
  course       int,
  ignition     boolean,
  unique (device_id, recorded_at)
);
create index on public.positions (vehicle_id, recorded_at desc);

create table public.vehicle_geo_state (
  vehicle_id      uuid primary key references public.vehicles (id),
  lat             double precision,
  lon             double precision,
  recorded_at     timestamptz,
  speed_kph       numeric(6, 1),
  course          int,
  ignition        boolean,
  geo_state       text not null default 'unknown' check (geo_state in ('unknown', 'inside', 'outside')),
  outside_since   timestamptz,
  outside_points  int not null default 0,
  updated_at      timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Breaches (FR-F4 to FR-F8). The badge shows while a breach is open
-- (vehicle still outside) or not yet acknowledged by the owner.
-- ---------------------------------------------------------------------------
create table public.breaches (
  id               uuid primary key default gen_random_uuid(),
  vehicle_id       uuid not null references public.vehicles (id),
  hire_id          uuid references public.hires (id),
  geofence_id      uuid not null references public.geofences (id),
  opened_at        timestamptz not null,
  exit_lat         double precision not null,
  exit_lon         double precision not null,
  closed_at        timestamptz,
  acknowledged_at  timestamptz,
  acknowledged_by  uuid references public.profiles (id),
  ack_note         text,
  created_at       timestamptz not null default now()
);
create unique index breaches_one_open_per_vehicle on public.breaches (vehicle_id) where closed_at is null;
create index on public.breaches (vehicle_id, opened_at desc);

create or replace function public.acknowledge_breach(p_breach uuid, p_note text default null)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_owner() then raise exception 'Only the owner can acknowledge a breach'; end if;
  update public.breaches
     set acknowledged_at = now(), acknowledged_by = auth.uid(), ack_note = nullif(trim(p_note), '')
   where id = p_breach and acknowledged_at is null;
  if not found then raise exception 'Breach not found or already acknowledged'; end if;
end $$;

-- ---------------------------------------------------------------------------
-- Notifications queue and push subscriptions
-- ---------------------------------------------------------------------------
create table public.push_subscriptions (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null default auth.uid() references public.profiles (id) on delete cascade,
  endpoint    text not null unique,
  p256dh      text not null,
  auth        text not null,
  created_at  timestamptz not null default now()
);

create table public.notifications (
  id                   uuid primary key default gen_random_uuid(),
  breach_id            uuid references public.breaches (id),
  kind                 text not null check (kind in ('breach_owner', 'breach_client')),
  channel              text not null check (channel in ('push', 'sms')),
  recipient            text not null,
  body                 text not null,
  status               text not null default 'pending'
                       check (status in ('pending', 'sending', 'sent', 'delivered', 'failed')),
  attempts             int not null default 0,
  last_error           text,
  provider_message_id  text,
  created_at           timestamptz not null default now(),
  sent_at              timestamptz,
  unique (breach_id, kind, channel, recipient)
);
create index on public.notifications (status) where status in ('pending', 'sending');

-- Provider tokens and similar. RLS on with no policies: service role only.
create table public.integration_state (
  key         text primary key,
  value       jsonb not null,
  updated_at  timestamptz not null default now()
);

create or replace function public.render_template(p_key text, p_vars jsonb)
returns text language plpgsql stable set search_path = public as $$
declare t text; k text;
begin
  select body into t from public.message_templates where key = p_key;
  for k in select jsonb_object_keys(p_vars) loop
    t := replace(t, '{{' || k || '}}', coalesce(p_vars ->> k, ''));
  end loop;
  return regexp_replace(t, '\{\{[a-z_]+\}\}', '', 'g');
end $$;

-- Queue the one owner alert and the one client warning for a new breach.
create or replace function public.queue_breach_notifications(p_breach uuid)
returns int language plpgsql security definer set search_path = public as $$
declare b public.breaches; v public.vehicles; h record; vars jsonb; owner_body text; n int := 0;
begin
  select * into b from public.breaches where id = p_breach;
  select * into v from public.vehicles where id = b.vehicle_id;
  select c.full_name, c.phone into h
    from public.hires hi join public.clients c on c.id = hi.client_id where hi.id = b.hire_id;

  vars := jsonb_build_object(
    'plate', v.plate,
    'time', to_char(b.opened_at at time zone 'Africa/Nairobi', 'DD Mon HH24:MI'),
    'client_name', coalesce(h.full_name, 'none (vehicle not on hire)'),
    'client_phone', coalesce(h.phone, ''),
    'company_name', (select company_name from public.app_settings limit 1)
  );
  owner_body := public.render_template('breach_owner', vars);

  -- Owner: web push to every subscribed owner device.
  insert into public.notifications (breach_id, kind, channel, recipient, body)
  select b.id, 'breach_owner', 'push', s.id::text, owner_body
    from public.push_subscriptions s join public.profiles p on p.id = s.user_id
   where p.role = 'owner' and p.active
  on conflict do nothing;
  get diagnostics n = row_count;

  -- Owners with no push subscription get SMS straight away (FR-N1 fallback).
  -- Failed pushes are switched to SMS by the notify function.
  insert into public.notifications (breach_id, kind, channel, recipient, body)
  select b.id, 'breach_owner', 'sms', p.phone, owner_body
    from public.profiles p
   where p.role = 'owner' and p.active and p.phone is not null
     and not exists (select 1 from public.push_subscriptions s where s.user_id = p.id)
  on conflict do nothing;

  -- Client: one automatic warning (FR-F4), only when the vehicle is on hire.
  if h.phone is not null then
    insert into public.notifications (breach_id, kind, channel, recipient, body)
    values (b.id, 'breach_client', 'sms', h.phone, public.render_template('breach_client', vars))
    on conflict do nothing;
  end if;
  return n;
end $$;

-- ---------------------------------------------------------------------------
-- Ingest one position (FR-G3, FR-F2 to FR-F7). Returns what happened.
-- ---------------------------------------------------------------------------
create or replace function public.ingest_position(
  p_provider    public.gps_provider,
  p_device_id   text,
  p_lat         double precision,
  p_lon         double precision,
  p_recorded_at timestamptz,
  p_speed_kph   numeric default null,
  p_course      int default null,
  p_ignition    boolean default null
) returns text language plpgsql security definer set search_path = public, extensions as $$
declare
  v_vehicle  uuid;
  v_state    public.vehicle_geo_state;
  v_fence    public.geofences;
  v_cfg      public.app_settings;
  v_point    extensions.geometry;
  v_breach   uuid;
  v_hire     uuid;
begin
  if p_lat is null or p_lon is null or p_lat not between -90 and 90 or p_lon not between -180 and 180
     or (p_lat = 0 and p_lon = 0) then
    return 'invalid_position';
  end if;
  if p_recorded_at is null or p_recorded_at > now() + interval '10 minutes' then
    return 'invalid_time';
  end if;

  select id into v_vehicle from public.vehicles
   where gps_provider = p_provider and gps_device_id = p_device_id;
  if v_vehicle is null then return 'unknown_device'; end if;

  v_point := ST_SetSRID(ST_MakePoint(p_lon, p_lat), 4326);

  insert into public.positions (vehicle_id, device_id, recorded_at, geom, speed_kph, course, ignition)
  values (v_vehicle, p_device_id, p_recorded_at, v_point, p_speed_kph, p_course, p_ignition)
  on conflict (device_id, recorded_at) do nothing;
  if not found then return 'duplicate'; end if;

  insert into public.vehicle_geo_state (vehicle_id) values (v_vehicle) on conflict do nothing;
  select * into v_state from public.vehicle_geo_state where vehicle_id = v_vehicle for update;

  -- Older than the live point: keep for history, do not move the marker
  -- and do not re-evaluate the geofence out of order.
  if v_state.recorded_at is not null and p_recorded_at <= v_state.recorded_at then
    return 'history_only';
  end if;

  update public.vehicle_geo_state
     set lat = p_lat, lon = p_lon, recorded_at = p_recorded_at, speed_kph = p_speed_kph,
         course = p_course, ignition = p_ignition, updated_at = now()
   where vehicle_id = v_vehicle;

  select * into v_fence from public.geofences where active;
  if not found then return 'stored_no_geofence'; end if;

  if ST_Covers(v_fence.geom, v_point) then
    update public.vehicle_geo_state
       set geo_state = 'inside', outside_since = null, outside_points = 0
     where vehicle_id = v_vehicle;
    update public.breaches set closed_at = p_recorded_at
     where vehicle_id = v_vehicle and closed_at is null;
    return case when found then 'breach_closed' else 'inside' end;
  end if;

  update public.vehicle_geo_state
     set geo_state = 'outside',
         outside_since = coalesce(outside_since, p_recorded_at),
         outside_points = outside_points + 1
   where vehicle_id = v_vehicle
  returning * into v_state;

  if exists (select 1 from public.breaches where vehicle_id = v_vehicle and closed_at is null) then
    return 'outside';
  end if;

  select * into v_cfg from public.app_settings limit 1;
  if v_state.outside_points < v_cfg.breach_min_points
     or p_recorded_at - v_state.outside_since < make_interval(secs => v_cfg.breach_min_seconds) then
    return 'outside_pending';
  end if;

  select id into v_hire from public.hires where vehicle_id = v_vehicle and returned_at is null;
  insert into public.breaches (vehicle_id, hire_id, geofence_id, opened_at, exit_lat, exit_lon)
  values (v_vehicle, v_hire, v_fence.id, p_recorded_at, p_lat, p_lon)
  returning id into v_breach;
  perform public.queue_breach_notifications(v_breach);
  return 'breach_opened';
end $$;

-- ---------------------------------------------------------------------------
-- Owner's live view: last position, stale flag and red badge (FR-F6, FR-G4).
-- ---------------------------------------------------------------------------
create or replace view public.vehicle_live with (security_invoker = true) as
select
  v.id as vehicle_id, v.plate, v.make, v.model, v.status, v.gps_provider, v.gps_device_id,
  g.lat, g.lon, g.recorded_at, g.speed_kph, g.course, g.ignition, g.geo_state,
  (g.recorded_at is null
    or g.recorded_at < now() - make_interval(mins => (select stale_after_minutes from public.app_settings limit 1))
  ) as is_stale,
  b.id as alert_breach_id, b.opened_at as alert_opened_at, b.closed_at as alert_closed_at,
  hs.client_name, hs.client_phone, hs.state as hire_state, hs.paid_until
from public.vehicles v
left join public.vehicle_geo_state g on g.vehicle_id = v.id
left join lateral (
  select * from public.breaches br
   where br.vehicle_id = v.id and (br.closed_at is null or br.acknowledged_at is null)
   order by br.opened_at desc limit 1
) b on true
left join public.hire_summary hs on hs.vehicle_id = v.id and hs.returned_at is null
where v.status <> 'archived';

-- Retention (NFR-6). Scheduled by the cron migration.
create or replace function public.purge_old_positions()
returns int language plpgsql security definer set search_path = public as $$
declare n int;
begin
  delete from public.positions
   where recorded_at < now() - make_interval(days => (select location_retention_days from public.app_settings limit 1));
  get diagnostics n = row_count;
  return n;
end $$;

-- Live map updates through Supabase Realtime (RLS still applies).
do $$
begin
  if exists (select 1 from pg_publication where pubname = 'supabase_realtime') then
    alter publication supabase_realtime add table public.vehicle_geo_state, public.breaches;
  end if;
end $$;
