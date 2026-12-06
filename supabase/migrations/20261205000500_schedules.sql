-- Scheduled jobs (pg_cron + pg_net). Skipped when the extensions are absent
-- (for example in the test database).
--
-- Before these jobs can call the edge functions, store two secrets once in
-- the Supabase SQL editor:
--   select vault.create_secret('https://<project-ref>.supabase.co', 'project_url');
--   select vault.create_secret('<a long random string>', 'cron_secret');
-- and set the same CRON_SECRET for the edge functions:
--   supabase secrets set CRON_SECRET=<the same string>

do $$
begin
  if not exists (select 1 from pg_available_extensions where name = 'pg_cron')
     or not exists (select 1 from pg_available_extensions where name = 'pg_net') then
    raise notice 'pg_cron or pg_net not available; schedules skipped';
    return;
  end if;

  create extension if not exists pg_cron;
  create extension if not exists pg_net with schema extensions;

  create or replace function public.call_edge_function(p_name text, p_body jsonb default '{}'::jsonb)
  returns bigint language sql security definer set search_path = public, extensions as $f$
    select net.http_post(
      url     := (select decrypted_secret from vault.decrypted_secrets where name = 'project_url')
                 || '/functions/v1/' || p_name,
      headers := jsonb_build_object(
                   'Content-Type', 'application/json',
                   'x-cron-secret', (select decrypted_secret from vault.decrypted_secrets where name = 'cron_secret')),
      body    := p_body,
      timeout_milliseconds := 25000
    );
  $f$;
  revoke execute on function public.call_edge_function(text, jsonb) from public, anon, authenticated;

  -- Poll Protrack every 30 s (it has no webhooks). FR-G4.
  perform cron.schedule('poll-gps', '30 seconds',
    $j$ select public.call_edge_function('gps-ingest', '{"mode":"poll"}') $j$);
  -- Send anything still queued (retries and fallbacks).
  perform cron.schedule('send-notifications', '1 minute',
    $j$ select public.call_edge_function('notify') $j$);
  -- Delete positions older than the retention period, daily at 03:00 Nairobi (00:00 UTC).
  perform cron.schedule('purge-positions', '0 0 * * *',
    $j$ select public.purge_old_positions() $j$);
end $$;
