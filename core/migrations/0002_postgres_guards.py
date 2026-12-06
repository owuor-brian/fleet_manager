"""Database-level guards on PostgreSQL (FR-A2, FR-P6, FR-H2, keep-one-owner).

These mirror the triggers of the previous Supabase schema so the rules hold
even for SQL run outside Django. The application enforces the same rules in
Python, so other database backends still behave correctly through the app.

A deliberate clean-up (the demo data remover) may lift them for one
transaction with: select set_config('fleet.allow_purge', 'on', true)
"""
from django.db import migrations

FORWARD = r"""
create or replace function fleet_purge_allowed() returns boolean language sql stable as $$
  select coalesce(current_setting('fleet.allow_purge', true), '') = 'on'
$$;

create or replace function fleet_forbid_change() returns trigger language plpgsql as $$
begin
  if fleet_purge_allowed() then
    if tg_op = 'DELETE' then return old; end if;
    return new;
  end if;
  raise exception '% rows cannot be changed or deleted', tg_table_name;
end $$;

create or replace function fleet_forbid_truncate() returns trigger language plpgsql as $$
begin
  raise exception '% cannot be truncated', tg_table_name;
end $$;

create trigger payments_append_only before update or delete on payments
  for each row execute function fleet_forbid_change();
create trigger payments_no_truncate before truncate on payments
  for each statement execute function fleet_forbid_truncate();
create trigger audit_log_append_only before update or delete on audit_log
  for each row execute function fleet_forbid_change();
create trigger audit_log_no_truncate before truncate on audit_log
  for each statement execute function fleet_forbid_truncate();

-- FR-H2: the rate, vehicle, client and start are fixed once a hire exists.
create or replace function fleet_hire_terms_fixed() returns trigger language plpgsql as $$
begin
  if not fleet_purge_allowed() and (
       new.daily_rate_minor is distinct from old.daily_rate_minor
    or new.vehicle_id is distinct from old.vehicle_id
    or new.client_id is distinct from old.client_id
    or new.start_at is distinct from old.start_at) then
    raise exception 'The terms of a hire cannot be changed';
  end if;
  return new;
end $$;
create trigger hires_terms_fixed before update on hires
  for each row execute function fleet_hire_terms_fixed();

-- Never leave the business without an active owner.
create or replace function fleet_keep_one_owner() returns trigger language plpgsql as $$
begin
  if fleet_purge_allowed() then return null; end if;
  if old.role = 'owner' and old.is_active
     and not exists (select 1 from users where role = 'owner' and is_active) then
    raise exception 'At least one active owner is required';
  end if;
  return null;
end $$;
create constraint trigger users_keep_one_owner after update or delete on users
  deferrable initially deferred
  for each row execute function fleet_keep_one_owner();
"""

REVERSE = r"""
drop trigger if exists users_keep_one_owner on users;
drop trigger if exists hires_terms_fixed on hires;
drop trigger if exists audit_log_no_truncate on audit_log;
drop trigger if exists audit_log_append_only on audit_log;
drop trigger if exists payments_no_truncate on payments;
drop trigger if exists payments_append_only on payments;
drop function if exists fleet_keep_one_owner();
drop function if exists fleet_hire_terms_fixed();
drop function if exists fleet_forbid_truncate();
drop function if exists fleet_forbid_change();
drop function if exists fleet_purge_allowed();
"""


# params=None: run as plain SQL, so the '%' in the messages is not read as a
# parameter placeholder and several statements can run in one call.
def forward(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(FORWARD, params=None)


def reverse(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(REVERSE, params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
        ("accounts", "0001_initial"),
        ("rentals", "0001_initial"),
    ]

    operations = [migrations.RunPython(forward, reverse)]
