# Fleet Management PWA: Requirements, Feature Phasing, Tech Stack

Internal fleet tool for a car rental company in Nairobi, Kenya. Not a booking site.

**Locale:** currency is Kenyan shillings (KES). The time zone is Africa/Nairobi (UTC+3, no daylight saving). Phone numbers are stored in international format, for example +2547XXXXXXXX. The GPS tracker provider is gps-go.com.

---

## 1. Requirements

### 1.1 Functional requirements

**Vehicles**
- FR-V1: Owner can create, edit and archive vehicles: plate, make, model, colour, year, GPS device ID, status.
- FR-V2: Vehicle status is one of Available, On hire, Maintenance, Archived.
- FR-V3: Each vehicle links to at most one GPS tracker device at a time.
- FR-V4: **Each vehicle has its own daily rate.** Only the Owner can set or change it. Every change is kept with its effective date and written to the audit log.

**Clients**
- FR-C1: Staff and owner can record a client's name, phone (for SMS/WhatsApp), national ID or licence number, and notes.
- FR-C2: The client's phone number is required, because the geofence auto-warning depends on it.

**Hires**
- FR-H1: A hire links one vehicle to one client, with a start timestamp and a daily rate.
- FR-H2: The vehicle's current daily rate is **copied onto the hire when it is created**. A later rate change by the owner does not alter existing hires.
- FR-H3: A vehicle can have only one open hire at a time. The database enforces this.
- FR-H4: A hire is closed by recording a return timestamp. Closing it calculates the final days charged and the balance.

**Time calculation (rolling 24 h, 2 h grace at final return only)**
- FR-T1: Day *n* of a hire covers `start + (n−1)×24h` to `start + n×24h`. Calendar midnight plays no part.
- FR-T2: `paid_until = start + paid_days × 24h`, where `paid_days` comes from payments (FR-P4).
- FR-T3: The 2 h grace applies **only when the vehicle is finally returned**. It never extends a hire that continues, and it never shifts the 24 h periods.
- FR-T4: Hire state while the vehicle is out:
  - **Active** when `now < paid_until`.
  - **Due back** when `paid_until ≤ now < paid_until + 2h`. Paid time has ended. A return in this window costs no extra day.
  - **Overdue** when `now ≥ paid_until + 2h` and the vehicle has not been returned. The next day is owed, counted from `paid_until`, not from the end of the grace window.
- FR-T5: Time remaining shows as days and hours (e.g. "2 d 5 h"). It counts down to `paid_until` and goes negative after it. The grace window is shown separately as "Due back, 1 h 20 m of grace left".
- FR-T6: Days charged at return is `max(1, floor((return − start − 2h) / 24h) + 1)`. The 2 h is subtracted once, for the final return only. This matches the Overdue rule exactly: a return at or after `paid_until + 2h` costs another day.
  - Return at 25 h 59 m: 1 day.
  - Return at exactly 26 h 00 m: 2 days, because the hire is Overdue at that moment.
  - Return at 26 h 01 m: 2 days.
  - A client who pays for a 2nd day while in the Due back window gets a period from 24 h to 48 h, not from 26 h to 50 h.
- FR-T7: The server stores and calculates all times in UTC and displays them in Africa/Nairobi time. The calculation lives in one shared, unit-tested function.

**Payments**
- FR-P1: Staff and owner can log a payment: hire, amount in KES, method, reference, date received, and who logged it. The methods are M-Pesa, Airtel Money and Bank transfer.
- FR-P2: The reference is required. The pair (method, reference) is unique, which blocks the same transaction being logged twice. M-Pesa references are stored in upper case and checked against the M-Pesa code format, 10 letters and digits, before saving.
- FR-P3: Money is stored as integer minor units (KES cents), never as floating point.
- FR-P4: A payment never buys part of a day. `paid_days = floor(total_paid / daily_rate)`, where `total_paid` is every payment on the hire minus reversals.
- FR-P5a: **The leftover is held as credit** on the hire: `credit = total_paid − paid_days × daily_rate`. Credit counts toward the next payment. For example, with a rate of KES 4,000, a payment of 6,000 gives 1 day and 2,000 credit. A later payment of 2,000 then completes a 2nd day.
- FR-P5b: When the hire is closed, the balance is `days_charged × daily_rate − total_paid`. A positive balance is owed by the client. A negative balance is credit due back to the client. The Owner records how it was settled.
- FR-P6: Payments cannot be edited or deleted. A mistake is fixed with a reversal entry that only the owner can create. Both entries go into the audit log.

**GPS and live map**
- FR-G0: The fleet uses two tracker platforms, **Protrack** and **gps-go.com**. Each vehicle records which platform its tracker is on. Each platform has its own adapter module that turns the provider's data into a standard position record. The rest of the app never sees a provider's format, so another provider can be added later.
- FR-G1: The system receives position updates: device ID (IMEI), latitude, longitude, timestamp, speed, and ignition if available.
  - **Protrack:** its documented open API is pull-only, so it is polled. Login is `md5(md5(password) + time)`, the token lasts 2 hours, and each request takes up to 100 IMEIs.
  - **gps-go.com:** webhooks if it offers them, otherwise polling. Waiting on vendor documentation (see Q5).
- FR-G2: A webhook endpoint checks the provider's signature or shared secret and rejects unsigned calls. If gps-go.com offers no signing, the endpoint uses a long secret token in the URL and accepts only the provider's IP addresses, if they are published.
- FR-G3: Processing is idempotent and order-aware. A duplicate is ignored. A point older than the latest stored point is saved to history but does not move the live marker.
- FR-G4: Polling runs every 30 to 60 s, within the provider's rate limits. With webhooks, polling is a fallback for devices that have gone quiet. A vehicle shows as "stale" after N minutes without data.
- FR-G4a: Coordinates must be standard GPS coordinates (WGS-84). Chinese platforms sometimes use a shifted system called GCJ-02, but the standard version applies the shift only inside China, so Nairobi positions should be unshifted. Before go-live, check each platform once by parking a vehicle at a known spot and comparing it on the map. If a platform turns out to shift Nairobi points, add a conversion in its adapter.
- FR-G5: The live map shows every vehicle's last position, status colour, last-update time and the geofence polygon. Markers update without a page reload.
- FR-G6: **Only the Owner can see vehicle locations.** Staff cannot see the map, coordinates or route history, and the database blocks them from position data.

**Geofence**
- FR-F1: The city boundary is an irregular polygon. The owner can import it as GeoJSON or draw and edit it on the map. Edits are audited.
- FR-F2: The containment check runs on the server for every new point, not in the browser.
- FR-F3: Each vehicle has a stored geofence state: Inside or Outside.
- FR-F4: An **Inside → Outside** transition opens a breach. It alerts the owner **once** and sends the client **one** automatic warning (SMS or WhatsApp). Later points that are still outside send nothing more.
- FR-F5: Debounce: a breach opens only after 2 consecutive outside points or 60 s outside, whichever comes later. This stops GPS jitter at the boundary from causing false alerts.
- FR-F6: While a breach is open, the vehicle carries a red badge on the Owner's map, vehicle list and dashboard. Staff do not see the badge, because it reveals where the vehicle is.
- FR-F7: An **Outside → Inside** transition closes the breach. The red badge clears only once the vehicle is back inside **and** the Owner has acknowledged the breach. Returning inside does not clear it. Acknowledging while the vehicle is still outside does not clear it either. The acknowledgement records who did it and when, with an optional note, and goes into the audit log. A later exit opens a new breach and sends new alerts.
- FR-F8: Every breach is kept with its open time, close time, alerts sent and their delivery status.

**Roles and access**
- FR-R1: There are two roles, Owner and Staff. There is one Owner account, or a small number of them.
- FR-R2: Staff can create clients and hires, log payments, and view vehicles, hires and balances. Staff see no location data of any kind.
- FR-R3: Only the Owner can change rates, manage users, edit the geofence, reverse payments, view locations, map and breaches, and read the audit log.
- FR-R4: The server enforces permissions through database row-level security and API checks. Hiding buttons is not enough.

**Audit log**
- FR-A1: Every create, update or delete on vehicles, hires, payments, rates, users and the geofence writes an audit row. The row holds the actor, the time, the action, the entity, and the values before and after.
- FR-A2: The audit log is append-only. No role, including Owner, can update or delete it.
- FR-A3: System actions are logged with a system actor. These include breach alerts, client warnings and webhook-driven state changes.
- FR-A4: The Owner can filter the log by entity, user and date range.

**Notifications**
- FR-N1: The Owner gets alerts by web push. SMS is the fallback, because web push on iOS needs the app installed and can be missed.
- FR-N2: Client warnings go out by SMS from editable templates, with WhatsApp as an option later. SMS uses a registered alphanumeric sender ID, which Kenyan networks require for business SMS.
- FR-N3: Each message's sent, delivered and failed status is stored.

### 1.2 Non-functional requirements
- NFR-1 **PWA**: the app installs to the home screen on Android and iOS 16.4 or later. It has a web app manifest, a service worker, and works full-screen.
- NFR-2 **Responsive**: phone-first for staff on the lot, and usable on a desktop for the owner.
- NFR-3 **Offline**: the app shell and the last-loaded lists of vehicles and hires can be read offline. Logging a payment needs a connection in the MVP, so the server can check for duplicate references at once.
- NFR-4 **Latency**: a marker moves within 5 s of the webhook arriving. A breach alert goes out within 60 s of the debounce condition being met.
- NFR-5 **Security**: HTTPS only. Webhook signatures are verified. Secrets stay server-side. Logins are by email and password or phone OTP, with optional two-factor for the Owner.
- NFR-6 **Data protection**: client ID numbers and location history are personal data. Location history is kept for a fixed period, configurable, with 90 days as the default. Kenya's Data Protection Act 2019 applies. The business should check whether it must register with the Office of the Data Protection Commissioner. Clients should be told at hire time that the vehicle is tracked.
- NFR-7 **Reliability**: webhooks are processed through a queue or retry so a brief outage loses no points. Backups run daily.
- NFR-8 **Scale**: designed for up to about 200 vehicles, each sending a point every 10 to 60 s. One city, one tenant.

---

## 2. Feature list

### MVP (Phase 1)
| Area | Feature |
|---|---|
| Auth | Owner and Staff logins, role-based access |
| Vehicles | CRUD, status, GPS device linking, per-vehicle daily rate |
| Clients | CRUD with required phone |
| Hires | Create and close, rate copied onto the hire, one open hire per vehicle |
| Payments | Log M-Pesa, Airtel Money or bank transfer with reference, duplicate check, credit carried forward, balance at close, reversal entries |
| Time | Rolling 24 h time remaining, 2 h grace at final return, Active, Due back and Overdue states on screen |
| GPS | gps-go.com adapter, webhook or polling ingest, idempotent, coordinate-system check, stale detection |
| Live map | Owner view of every vehicle, live updates, geofence overlay |
| Geofence | Polygon import and edit, server-side check, debounced breach, one owner alert, one client warning, red badge |
| Audit | Append-only log, owner viewer with filters |
| PWA | Installable, offline app shell, web push for the owner |
| Dashboard | Counts of on hire, available, due back, overdue and breaches, plus today's payments |

### Phase 2
- **Route history**: replay a vehicle's track by hire or by date range, with distance and stop detection.
- **Overdue alerts**: automatic owner alert and client reminder when a hire becomes Due back and again at Overdue, with escalation rules.
- **Payment reminders**: an SMS to the client before `paid_until`, for example 6 h before.
- **Offline payment queue**: payments logged offline sync later, with conflict handling.

### Phase 3
- **Compliance reminders**: insurance, road licence, inspection and service due dates per vehicle, with alerts ahead of each.
- **Maintenance log** and mileage tracking from GPS odometer data.
- **Reports**: revenue by vehicle and period, utilisation, breach history, exportable to CSV or PDF.
- **Payment integration**: if the business takes payments through an M-Pesa Paybill or Till number, Safaricom's Daraja API can send a confirmation for each payment. The app would then record and match payments automatically instead of staff logging them by hand. Bank statements could be imported and matched the same way.

---

## 3. Proposed tech stack

> **Update (December 2026):** the app now uses option B below: **Django with server-rendered templates on PostgreSQL**. Supabase and React are no longer used. Row-level security is replaced by role checks in every Django view and service function. The audit log is written by Django and protected by PostgreSQL triggers. PostGIS is replaced by a server-side point-in-polygon check, and Realtime by polling the live map every 5 s. The rest of this section is kept as the original analysis. See the README for the current setup.

### Recommendation
| Layer | Choice |
|---|---|
| Frontend | **React + TypeScript + Vite**, with `vite-plugin-pwa` (Workbox) for the manifest and service worker |
| UI | Tailwind CSS with a component kit such as shadcn/ui |
| Map | **Leaflet** with a commercial tile provider's free tier, for example MapTiler or Stadia |
| Backend and database | **Supabase**: Postgres with **PostGIS**, Auth, row-level security, Realtime, Edge Functions, pg_cron |
| GPS ingest | A Supabase Edge Function holding the gps-go.com adapter. It takes webhooks or polls the API, writes each point, then runs the geofence check in SQL |
| Scheduled jobs | pg_cron for polling gps-go.com, stale detection and, later, overdue and compliance checks |
| Push | Web Push with VAPID keys, sent from an Edge Function |
| SMS | **Africa's Talking**. It is based in Nairobi, reaches Safaricom, Airtel and Telkom numbers, and costs much less per Kenyan SMS than Twilio. Its sender ID registration is handled locally. Twilio is the fallback if WhatsApp messages become a priority |
| Hosting | Static PWA on Cloudflare Pages, Vercel or Netlify. Backend on Supabase's managed cloud |
| Tests | Vitest unit tests for the time calculation, pgTAP or SQL tests for row-level security and geofence logic, Playwright for key flows |

**Why this fits.** The hard parts are relational money data, server-enforced roles, polygon checks, live updates and an append-only audit log. Postgres with PostGIS and row-level security covers all five natively. Supabase adds auth, realtime and serverless functions without running servers. The audit log can be built with database triggers, so it cannot be bypassed by any client.

### Options considered and their tradeoffs

**Backend**
| Option | Strengths | Weaknesses |
|---|---|---|
| **A. Supabase** (recommended) | Fastest to build. PostGIS for geofencing. Row-level security for roles. Realtime for the map. Triggers for audit. It is plain Postgres underneath, so the data can move elsewhere. | Edge Functions run Deno, with short time limits. Realtime has connection quotas on lower tiers. Some lock-in to Supabase Auth and its APIs. The paid tier is needed for production, about USD 25/month. |
| B. Custom API: Node (NestJS or Fastify) or Django, with Postgres and PostGIS, Redis and WebSockets, on a VPS, Render or Fly.io | Full control. No platform limits. Long-running workers suit high-frequency GPS and queues. Django admin gives an owner back office for free. | More to build: auth, WebSockets, queues, deployments, backups, monitoring. Slower to an MVP and needs ongoing ops work. |
| C. Firebase (Firestore + Cloud Functions) | Good offline sync and push on Android. Generous free tier. | No polygon queries and weak relational integrity for money and hires. Unique-reference checks and an append-only audit are harder. Not recommended here. |

**Frontend framework**
| Option | Strengths | Weaknesses |
|---|---|---|
| **React + Vite SPA** (recommended) | Simple static build. Mature PWA plugin. No server rendering needed for a logged-in internal tool. Largest pool of developers. | Client-side only, so first load is a little heavier. That matters little for an installed PWA. |
| Next.js | Server routes could host the webhook. Good if a public site comes later. | Server rendering adds complexity and is no help behind a login. PWA support is less smooth. |
| SvelteKit or Vue | Smaller bundles and a pleasant developer experience. | Smaller ecosystem and hiring pool. |

**Maps**
| Option | Strengths | Weaknesses |
|---|---|---|
| **Leaflet** (recommended for MVP) | Simple and light. Easy markers, polygons and drawing with Leaflet.draw or Geoman. Fine for a few hundred vehicles. | Raster tiles look less sharp. Slower for long route-replay polylines. |
| MapLibre GL | Vector tiles and smooth rendering. Handles route history and many points well. | Steeper learning curve. Drawing polygons needs extra plugins. |
| Google Maps | Familiar to users. Strong local map data in many cities. | Per-load billing. Terms restrict some tracking uses and mixing with other data. Ties the app to Google. |

Leaflet can be swapped for MapLibre in Phase 2 if route replay needs it. The map is a thin layer, and the geofence logic stays on the server either way.

**PWA limits to plan for**
- On iOS, web push works only once the app is installed to the home screen, on iOS 16.4 or later. That is why owner alerts fall back to SMS.
- iOS can clear stored offline data for PWAs that go unused for a while. The server stays the source of truth.
- Background GPS from the phone is not needed, because the vehicle trackers supply locations.

---

## 4. Data model sketch
`users(id, role)` · `vehicles` · `gps_devices` · `clients` · `vehicle_rates(vehicle_id, daily_rate_minor, effective_from, set_by)` · `hires(vehicle_id, client_id, start_at, daily_rate_snapshot, returned_at, days_charged, settlement_note)` · `payments(hire_id, amount_minor, method, reference, received_at, logged_by, reverses_payment_id)` with unique `(method, reference)` · `positions(device_id, ts, geom, speed)` · `vehicle_geo_state(vehicle_id, state, outside_since, consecutive_outside)` · `geofences(geom polygon, version)` · `breaches(vehicle_id, hire_id, opened_at, closed_at, acknowledged_by, acknowledged_at, ack_note)` · `notifications(type, target, channel, status)` · `audit_log(actor, action, entity, entity_id, before jsonb, after jsonb, at)`.

---

## 5. Assumptions and open questions
- **Q1 Grace scope**: resolved. The 2 h grace applies only at final return (FR-T3 to FR-T6).
- **Q2 Partial payments**: resolved. Leftover money is held as credit (FR-P4 to FR-P5b).
- **Q3 Staff location access**: resolved. Staff see no location data (FR-G6, FR-R2).
- **Q4 Red badge**: resolved. It stays until the vehicle is back inside and the Owner has acknowledged the breach (FR-F7).
- **Q5 GPS providers**: the fleet's trackers are on two platforms. Protrack is resolved: its open API is documented at protrack365.com/api.html and the adapter is built. gps-go.com, run by Shenzhen Chaowei Liankong Technology, is still open. Its website has no public API or webhook documentation, so these must be requested from the vendor or the reseller that supplied the trackers:
  - API base URL and how to authenticate, such as an API key or token.
  - Whether it can push positions by webhook, and how those calls are signed.
  - The position fields and their format, and whether coordinates are WGS-84 or GCJ-02.
  - Rate limits and the fastest allowed polling interval.
  - A test account or a sample response.
- **Q6 Country**: resolved. Nairobi, Kenya (see Locale at the top).
- **Q7 Rates**: resolved. Each vehicle has its own rate (FR-V4).
- **New assumptions**: the payment methods are M-Pesa, Airtel Money and bank transfer. Staff cannot see the breach badge. Both are easy to change.

---
