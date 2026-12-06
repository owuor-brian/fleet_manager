# Fleet Manager

Installable web app (PWA) for a Nairobi car rental fleet: vehicles, clients, hires, payments, rolling 24-hour rental time, live GPS map, city boundary alerts and an audit log. Requirements are in [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

## How it is built

| Part | What it uses |
|---|---|
| Web app | React, TypeScript, Vite, Tailwind, `vite-plugin-pwa` |
| Map | Leaflet, with Geoman for drawing the boundary |
| Database and rules | Supabase Postgres with PostGIS. Roles, rental maths, the geofence and the audit log are enforced in the database (`supabase/migrations`) |
| Server functions | Supabase Edge Functions: `gps-ingest`, `notify`, `admin-users` |
| Schedules | `pg_cron`: poll Protrack every 30 s, send queued messages every minute, purge old positions daily |
| SMS | Africa's Talking |
| Push | Web Push with VAPID keys |

## Try the demo (no accounts needed)

```bash
npm install
npm run demo
```

Open the address it prints, then click **Owner** or **Staff** on the sign-in page. The demo runs the real database rules inside your browser, with sample vehicles, clients, hires and payments. Hired cars move on the map, and every few minutes KDA 101A drives up Thika Road past the boundary, so you can watch a breach open, the red badge appear, and the owner alert and client SMS show on screen. Nothing is actually sent.

- The first visit downloads about 36 MB (the database engine and PostGIS) and takes a few seconds to set up. Later visits are quick.
- Data stays in that browser until you click **Reset** on the yellow demo badge. Use one tab at a time.
- To put the demo online for free, run `npm run build:demo` and upload the `dist` folder to Cloudflare Pages or Netlify.

## Run the tests

```bash
npm install
npm test
```

The database tests load the real migrations into an in-process Postgres with PostGIS (PGlite), so no Docker is needed. They cover roles, payments, credit, the 24-hour and grace rules, geofence debounce, the once-per-breach alerts, the red badge and the audit log.

## Set up a Supabase project

1. Create a project at supabase.com. Choose the region with the lowest latency to Nairobi.
2. Install the Supabase command-line tool, then link and push the schema:
   ```bash
   npx supabase login
   npx supabase link --project-ref <project-ref>
   npx supabase db push
   ```
3. In Authentication settings, turn off public sign-ups. The owner invites everyone else.
4. Create the first owner. In Authentication, add a user with the owner's email, then run this in the SQL editor:
   ```sql
   update public.profiles set role = 'owner', full_name = 'Owner name', phone = '+2547XXXXXXXX'
   where id = (select id from auth.users where email = 'owner@example.com');
   ```
5. Generate web push keys:
   ```bash
   npx web-push generate-vapid-keys
   ```
6. Set the function secrets listed in `.env.example`, then deploy the functions:
   ```bash
   npx supabase secrets set CRON_SECRET=... GPS_WEBHOOK_SECRET=... PROTRACK_ACCOUNT=... PROTRACK_PASSWORD=... \
     AT_USERNAME=... AT_API_KEY=... AT_SENDER_ID=... AT_DLR_SECRET=... \
     VAPID_PUBLIC_KEY=... VAPID_PRIVATE_KEY=... VAPID_SUBJECT=mailto:... APP_ORIGIN=https://<your app>
   npx supabase functions deploy gps-ingest
   npx supabase functions deploy notify
   npx supabase functions deploy admin-users
   ```
7. Turn on the schedules. In Database > Extensions, enable `pg_cron` and `pg_net`. Then store two values in the SQL editor:
   ```sql
   select vault.create_secret('https://<project-ref>.supabase.co', 'project_url');
   select vault.create_secret('<same value as CRON_SECRET>', 'cron_secret');
   ```
   Then run `supabase/migrations/20261205000500_schedules.sql` again in the SQL editor. It skips itself on databases that lack the two extensions.
8. In Africa's Talking, set the SMS delivery report URL to
   `https://<project-ref>.supabase.co/functions/v1/notify?dlr=<AT_DLR_SECRET>`.
9. Copy `.env.example` to `.env.local`, fill in the `VITE_` values, then run the app:
   ```bash
   npm run dev
   ```
   To deploy it, run `npm run build` and host the `dist` folder on Cloudflare Pages, Netlify or Vercel. Set the host to send every unknown path to `index.html`.

## First use

1. Sign in as the owner. Open **Boundary** and draw the Nairobi boundary, or import a GeoJSON file. Breaches are only detected once it is saved.
2. Open **Settings**, turn on alerts for this device and save your phone number for the SMS fallback.
3. Add vehicles in **Vehicles**, set each one's daily rate, and enter its tracker platform and IMEI.
4. Invite staff from **Settings**.

## Trackers

- **Protrack** works now. It has no webhooks, so positions are polled every 30 seconds, up to 100 trackers per request.
- **gps-go.com** is not connected yet, because it publishes no API documentation. Its vehicles can be added, but they will show "No position yet" until the adapter in `supabase/functions/_shared/gps/gpsgo.ts` is written. That file lists what to ask the vendor for.
- **Coordinates:** check once that positions land where the car really is. Park at a known spot and compare it on the map. Chinese platforms normally shift coordinates only inside China, so Nairobi positions should be correct.

### Simulate a vehicle

Add a vehicle with tracker platform Protrack and IMEI `SIM-001`, start a hire for it, then run:

```bash
GPS_INGEST_URL=https://<project-ref>.supabase.co/functions/v1/gps-ingest \
GPS_WEBHOOK_SECRET=<same as the secret> npm run simulate:gps -- --device SIM-001
```

The car drives from the CBD out along Thika Road past the boundary, waits, and comes back. Watch the map, the red badge, the owner alert and the client SMS.

## Project layout

```
src/                     web app (pages, components, lib)
src/lib/hireTime.ts      rental time rules, mirrored in SQL
src/sw.ts                service worker: offline shell, push alerts
src/demo/                demo mode: in-browser database, sample data, moving cars
supabase/migrations/     schema, rules, RLS, audit log, schedules
supabase/functions/      gps-ingest, notify, admin-users, shared code
tests/db/                database tests against the real migrations
scripts/                 GPS simulator, icon generator
```
