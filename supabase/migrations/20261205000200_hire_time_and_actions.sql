-- Rental time rules (FR-T*) and the actions that change hires and payments.
-- The same rules are implemented in src/lib/hireTime.ts for the live
-- countdown; tests/db and src/lib tests run the same cases against both.

-- Days charged when the vehicle is returned (FR-T6).
-- Periods are rolling 24 h from start. The grace is subtracted once, at the
-- final return only. Charge = floor((elapsed - grace) / 24h) + 1, minimum 1.
-- This agrees exactly with the Overdue rule: a return at or after
-- paid_until + grace costs another day.
create or replace function public.days_charged_at(
  p_start timestamptz, p_returned timestamptz, p_grace_minutes int
) returns int language sql immutable as $$
  select greatest(
    1,
    floor((extract(epoch from (p_returned - p_start)) - p_grace_minutes * 60) / 86400)::int + 1
  );
$$;

create or replace function public.paid_days(p_total_paid bigint, p_rate bigint)
returns int language sql immutable as $$
  select (greatest(p_total_paid, 0) / p_rate)::int;
$$;

-- Settings are owner-only, but staff need the grace period for hire status.
create or replace function public.return_grace_minutes()
returns int language sql stable security definer set search_path = public as $$
  select return_grace_minutes from public.app_settings limit 1;
$$;

-- Read model for hires. security_invoker makes the caller's RLS apply.
create or replace view public.hire_summary with (security_invoker = true) as
with s as (select public.return_grace_minutes() as grace),
pay as (
  select hire_id, sum(amount_minor)::bigint as total_paid, max(received_at) as last_payment_at
  from public.payments group by hire_id
)
select
  h.id, h.vehicle_id, h.client_id, h.start_at, h.daily_rate_minor, h.returned_at,
  h.days_charged, h.settled_at, h.settlement_note, h.notes, h.created_at,
  v.plate, v.make, v.model,
  c.full_name as client_name, c.phone as client_phone,
  coalesce(pay.total_paid, 0) as total_paid_minor,
  pay.last_payment_at,
  f.paid_days,
  h.start_at + make_interval(hours => 24 * f.paid_days) as paid_until,
  coalesce(pay.total_paid, 0) - f.paid_days::bigint * h.daily_rate_minor as credit_minor,
  s.grace as grace_minutes,
  case
    when h.returned_at is not null then 'returned'
    when now() < h.start_at + make_interval(hours => 24 * f.paid_days) then 'active'
    when now() < h.start_at + make_interval(hours => 24 * f.paid_days, mins => s.grace) then 'due_back'
    else 'overdue'
  end as state,
  coalesce(h.days_charged, public.days_charged_at(h.start_at, now(), s.grace)) as days_charged_so_far,
  coalesce(h.days_charged, public.days_charged_at(h.start_at, now(), s.grace))::bigint * h.daily_rate_minor
    - coalesce(pay.total_paid, 0) as balance_minor
from public.hires h
join public.vehicles v on v.id = h.vehicle_id
join public.clients c on c.id = h.client_id
cross join s
left join pay on pay.hire_id = h.id
cross join lateral (select public.paid_days(coalesce(pay.total_paid, 0), h.daily_rate_minor) as paid_days) f;

comment on column public.hire_summary.balance_minor is
  'Returned hire: positive = client owes, negative = credit due back. Open hire: what is owed if returned now.';

-- Record the return (FR-H4). Staff and owner.
create or replace function public.close_hire(p_hire uuid, p_returned_at timestamptz default now())
returns void language plpgsql security definer set search_path = public as $$
declare h public.hires; v_grace int;
begin
  if not public.is_member() then raise exception 'Not allowed'; end if;
  select * into h from public.hires where id = p_hire for update;
  if not found then raise exception 'Hire not found'; end if;
  if h.returned_at is not null then raise exception 'Hire is already closed'; end if;
  if p_returned_at <= h.start_at then raise exception 'Return time must be after the start'; end if;
  if p_returned_at > now() + interval '5 minutes' then raise exception 'Return time cannot be in the future'; end if;
  select return_grace_minutes into v_grace from public.app_settings limit 1;
  update public.hires
     set returned_at = p_returned_at,
         days_charged = public.days_charged_at(h.start_at, p_returned_at, v_grace)
   where id = p_hire;
  update public.vehicles set status = 'available', updated_at = now()
   where id = h.vehicle_id and status = 'on_hire';
end $$;

-- Owner records how the final balance was settled (FR-P5b).
create or replace function public.settle_hire(p_hire uuid, p_note text)
returns void language plpgsql security definer set search_path = public as $$
begin
  if not public.is_owner() then raise exception 'Only the owner can settle a hire'; end if;
  if length(trim(coalesce(p_note, ''))) = 0 then raise exception 'A settlement note is required'; end if;
  update public.hires
     set settled_at = now(), settled_by = auth.uid(), settlement_note = trim(p_note)
   where id = p_hire and returned_at is not null and settled_at is null;
  if not found then raise exception 'Hire must be returned and not yet settled'; end if;
end $$;

-- Owner reverses a mistaken payment (FR-P6).
create or replace function public.reverse_payment(p_payment uuid, p_reason text)
returns uuid language plpgsql security definer set search_path = public as $$
declare p public.payments; v_id uuid;
begin
  if not public.is_owner() then raise exception 'Only the owner can reverse a payment'; end if;
  select * into p from public.payments where id = p_payment;
  if not found then raise exception 'Payment not found'; end if;
  if p.reverses_payment_id is not null then raise exception 'A reversal cannot be reversed'; end if;
  insert into public.payments (hire_id, amount_minor, method, reference, received_at, logged_by, reverses_payment_id, reason)
  values (p.hire_id, -p.amount_minor, p.method, p.reference, now(), auth.uid(), p.id, trim(p_reason))
  returning id into v_id;
  return v_id;
exception when unique_violation then
  raise exception 'This payment has already been reversed';
end $$;
