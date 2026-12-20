# Fleet Manager

Installable web app (PWA) for a Nairobi car rental fleet. It covers vehicles, clients, hires, payments, rolling 24-hour rental time, a live GPS map, city-boundary alerts, reports and an audit log. The requirements are in [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

It is a server-rendered **Django** application on **PostgreSQL**, hosted on [Neon](https://neon.com). It replaces the earlier React, Vite and Supabase version.

Already set up and just need to start it again? See [docs/RUNNING.md](docs/RUNNING.md).

| Part | What it uses |
|---|---|
| Web pages | Django templates, plain CSS, a little JavaScript (no build step) |
| Data and rules | PostgreSQL through the Django ORM. Constraints, plus database triggers that keep payments and the audit log append-only |
| Sign-in and roles | Django authentication. Two roles, **Owner** and **Staff**, checked on the server for every page and action |
| Map | Leaflet, with Geoman for drawing the boundary (served from `static/vendor`) |
| GPS | Protrack polling, a signed webhook, and a gps-go.com placeholder |
| Messages | Africa's Talking SMS and Web Push, both optional |
| Scheduled jobs | `manage.py run_worker`: polls Protrack every 30 s, sends queued messages every minute, purges old positions daily |

## A clean start

A new database is empty. There are no vehicles, clients, hires, bookings, payments, GPS positions, breaches, alerts, notifications, audit entries or user accounts. Migrations and start-up never add sample data. Every vehicle you add starts as **Available**. The dashboard shows zero for everything until you enter real records.

## 1. Install

You need Python 3.12 or later, and a PostgreSQL 14 or later database. The next step
sets one up on Neon, so you do not have to install PostgreSQL yourself.

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Configure the database and the environment

Copy the example settings first:

```bash
cp .env.example .env
```

### The database, on Neon

Install the Neon CLI and link a project. `neon init` writes `DATABASE_URL` and the
other Neon values straight into `.env`:

```bash
npm i -g neon
neon login
neon init --no-config
```

`--no-config` matters: without it the CLI also writes a `neon.ts` and pulls in the
`@neon/config` and `@neon/env` JavaScript packages, which this Django project
cannot use.

Work on a branch rather than the default one. A Neon branch is a copy-on-write
clone, so make one wherever you would make a git branch:

```bash
neon checkout dev --create
```

That also rewrites `DATABASE_URL` in `.env` to point at the new branch.

### Or a local PostgreSQL

If you would rather run PostgreSQL yourself, create a database and a user, for
example in `psql` as an admin:

```sql
CREATE USER fleet WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE fleet OWNER fleet;
```

Then set `DATABASE_URL` by hand:

```
DATABASE_URL=postgres://fleet:choose-a-strong-password@localhost:5432/fleet
```

### The rest of the settings

Whichever database you chose, these are the minimum values for running locally:

```
DJANGO_SECRET_KEY=<python -c "import secrets; print(secrets.token_urlsafe(50))">
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1
```

`.env` is read automatically, and real environment variables take priority over it,
so an exported `DATABASE_URL` silently overrides the file. Never commit `.env`, and
never commit `.neon`, which records the linked project and current branch. Every
external service (SMS, push, Protrack, the webhook) is optional. When one is not
configured, the app says so and sends or polls nothing.

## 3. Create the tables

```bash
python manage.py migrate
```

## 4. Create the owner

```bash
python manage.py createsuperuser
```

It asks for an email, a name and a password. That account is an **Owner**. Owners can also open the Django admin at `/admin/`. Add staff and other owners in the app under **Settings → People**. The app always keeps at least one active owner.

## 5. Run it

```bash
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in. To poll Protrack and send messages, run the worker in a second terminal:

```bash
python manage.py run_worker
```

## 6. Run the tests

```bash
python manage.py test
```

The tests need the database user to be allowed to create a test database. On Neon
the `neondb_owner` role already can. On a local PostgreSQL, grant it with
`ALTER USER fleet CREATEDB;`. They cover:

- the clean database and the dashboard showing zero
- sign-in, owner and staff permissions, and CSRF
- vehicle availability, hire creation, return and cancellation
- payments, credit, reversals, and the 24-hour and grace rules
- GPS ingest and invalid payloads, geofence breaches, and that each alert is sent once
- the audit log, page rendering, PWA routes, and the optional demo data
- SMS and push sending, always mocked so nothing is really sent

Some tests check the PostgreSQL triggers, so run them on PostgreSQL.

## First use

1. Sign in as the owner. Open **Boundary** and draw the Nairobi boundary, or import a GeoJSON file. Breaches are detected only once a boundary is saved.
2. Open **Settings**. Save your phone number for SMS alerts, and turn on push alerts on this device.
3. Add vehicles in **Vehicles**. Set each one's daily rate, tracker platform and IMEI.
4. Add staff in **Settings → People**.

## Rules worth knowing

- **Rental time:** day *n* runs from `start + (n−1)×24h` to `start + n×24h`. A hire is Active until `paid_until`, then Due back during the grace period (default 2 h), then Overdue. Days charged at return are `max(1, floor((return − start − grace) / 24h) + 1)`. The code is in [rentals/hire_time.py](rentals/hire_time.py).
- **Payments** can never be edited or deleted. The owner fixes a mistake with a reversal. A leftover amount stays on the hire as credit. M-Pesa codes must be 10 letters and digits, and a reference can be logged only once.
- **Cancel hire** (owner only) is for a hire started by mistake that has no money on it. The vehicle becomes Available again.
- **Staff see no location data:** no map, alerts, boundary or tracker IDs. Rates, reports, settings, people and the audit log are owner-only.

## GPS trackers

- **Protrack** is polled every 30 seconds by the worker (`PROTRACK_ACCOUNT` and `PROTRACK_PASSWORD`).
- **Signed webhook:** `POST /gps/webhook/` with the header `X-Signature: hex(HMAC-SHA256(body, GPS_WEBHOOK_SECRET))` and this body:
  `{"positions": [{"provider": "protrack", "device_id": "...", "lat": -1.29, "lon": 36.82, "recorded_at": "2026-12-06T10:00:00+03:00", "speed_kph": 40, "ignition": true}]}`
- **gps-go.com** publishes no API documentation yet. `/gps/gpsgo/<GPSGO_WEBHOOK_TOKEN>/` checks the token, then answers *501 Not Implemented*. [tracking/adapters/gpsgo.py](tracking/adapters/gpsgo.py) lists what to ask the vendor for.

## Messages

- **SMS:** set `AT_USERNAME`, `AT_API_KEY` and, optionally, `AT_SENDER_ID`. Use `sandbox` as the username for testing. Point Africa's Talking delivery reports at `https://<host>/notifications/dlr/?secret=<AT_DLR_SECRET>`.
- **Web push:** run `python manage.py generate_vapid_keys`. Copy the two values into `.env` and set `VAPID_SUBJECT=mailto:<owner email>`. If push fails, owner alerts fall back to SMS.

## Optional sample data (testing only)

Sample data is **off by default**, never added automatically, and refused unless the environment sets `ALLOW_DEMO_DATA=true`. Never set that in production.

```bash
# in a test deployment, with ALLOW_DEMO_DATA=true
python manage.py demo_data seed --confirm               # sample vehicles (all Available) and sample clients
python manage.py demo_data seed --confirm --with-hires  # plus sample hires, payments and GPS history
python manage.py simulate_gps --demo-fleet              # move the sample cars on the map
python manage.py demo_data remove --confirm             # delete every sample record again
```

The seed command prints passwords for two sample accounts. Every sample record is labelled **Sample**. Messages about sample vehicles are never sent. `demo_data remove` deletes the sample records, everything linked to them, and their audit entries.

## Deploying

- Set `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS` and `DATABASE_URL`. Set `DJANGO_BEHIND_PROXY=true` when HTTPS ends at a proxy, and `DJANGO_TRUSTED_PROXY_COUNT` to the number of proxies in front of the app (usually `1`) so rate limits see each caller's own address.
- Never deploy with `DJANGO_DEBUG=true`, `ALLOW_DEMO_DATA=true` or `DEMO_AUTO_LOGIN` set. `docker compose` reads `.env`, so check it before starting the stack anywhere others can reach.
- Sign-in is rate limited: 10 failed attempts for one email, or 30 from one IP address, lock sign-in for 15 minutes (the admin sign-in too). Password-reset emails are capped at 3 per address and 5 per IP address per hour.
- Run `python manage.py migrate` and `python manage.py collectstatic`. WhiteNoise serves the static files.
- Run two processes, the web server and the worker (see the [Procfile](Procfile)). Where a worker process is not possible, call `POST /tasks/poll-gps/`, `/tasks/send-notifications/` and `/tasks/purge-positions/` from a scheduler, with the `X-Cron-Secret` header.
- Docker: `docker compose up --build` starts PostgreSQL, the web app and the worker. Set `POSTGRES_PASSWORD` and `DJANGO_SECRET_KEY` in `.env` first. Compose sets its own `DATABASE_URL` for the bundled database, so it ignores a Neon one in `.env`.
- On Neon, use the **pooled** `DATABASE_URL` that `neon env pull` writes. Deploy from a branch you keep for production, and remember Neon compute scales to zero when idle, so the first request after a quiet spell is slower.

**Moving from the Supabase version:** this version no longer uses Supabase, Supabase Auth, Edge Functions, pg_cron or the static Netlify build. A deployment needs a host that runs Python, a PostgreSQL database, and a second process (or an external scheduler) for the jobs. Users and data are not migrated automatically. The Supabase version was never used in production, so the new database starts empty.

## Project layout

```
fleet/           settings and URLs
accounts/        users, roles, sign-in, people management
core/            dashboard, reports, settings, audit log, PWA, scheduled jobs, demo data
rentals/         vehicles, rates, clients, hires, payments, rental-time rules
tracking/        positions, geofence, breaches, map, GPS adapters and webhooks
notifications/   SMS, web push, message queue, delivery reports
templates/       page templates
static/          CSS, JavaScript, icons, vendored Leaflet and Geoman
```
