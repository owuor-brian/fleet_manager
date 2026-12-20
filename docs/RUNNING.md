# Running Fleet Manager day to day

How to start the app again on a machine that is **already set up**. For a first-time
install on a fresh machine, follow [`README.md`](../README.md) instead.

**Note:** the README's step 2 still describes a local PostgreSQL server. Since
2026-12-20 this project uses hosted Postgres on Neon, so `DATABASE_URL` already
points at the cloud and there is no local database to start.

---

## Start it

Open a terminal in the project root and run:

```powershell
.\.venv\Scripts\python.exe manage.py runserver
```

Then open <http://127.0.0.1:8000> and sign in.

Leave the terminal open. Closing it stops the server. Stop it deliberately with
`Ctrl-C`.

There is nothing else to start: no local database, no worker, no build step. The
first page load may take a few seconds because Neon's compute scales to zero when
idle and has to wake up. That is normal, not a fault.

---

## What persists between sessions

| Survives | Notes |
| --- | --- |
| The Neon `dev` branch | No expiry. Schema and accounts stay as you left them. |
| `.env` | On disk, gitignored. Holds `DATABASE_URL` and the Django secret key. |
| `.neon` | Pins the org, project and current branch. No secrets. Gitignored. |
| `cloudflared` | Installed at `%LOCALAPPDATA%\Programs\cloudflared`, on the user PATH. |

Nothing in a temporary folder survives: logs, screenshots and any scratch copies of
`.env` are cleared on reboot or routine cleanup. Never leave the only copy of a
credential there.

---

## Database

The app talks to a Neon Postgres branch. Useful commands:

```powershell
neon branch list                  # which branches exist, and which is current
neon checkout <name>              # switch branch; also rewrites DATABASE_URL in .env
neon checkout <name> --create     # new branch, copy-on-write from the current one
neon diff                         # schema difference against the parent branch
neon env pull                     # refresh .env after rotating a credential
```

Branch a database wherever you would branch git. `production` is deliberately kept
**empty** — development happens on `dev`.

After pulling changes that add migrations:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

---

## Sharing it publicly

Quick tunnel, no account needed:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

It prints a **new random hostname every run**. Two things must happen before it
works, or Django answers `400 DisallowedHost`:

1. Add the hostname to `DJANGO_ALLOWED_HOSTS` in `.env`, comma-separated.
2. Add `https://<hostname>` to `DJANGO_CSRF_TRUSTED_ORIGINS`, or logging in fails.

Then restart the server so it rereads `.env`.

**Turn debug off while the app is public.** With `DJANGO_DEBUG=true`, any error
renders a full traceback, local variables and settings to whoever has the link,
with a live database behind it. Set `DJANGO_DEBUG=false` and add:

```
DJANGO_SECURE_SSL_REDIRECT=false
DJANGO_HSTS_SECONDS=0
```

`SECURE_SSL_REDIRECT` defaults to on when debug is off, and because the tunnel
terminates TLS at its edge and forwards plain HTTP, leaving it on causes a redirect
loop. `HSTS_SECONDS=0` avoids pinning a year of HSTS onto a shared tunnel domain.

Static files still work with debug off: WhiteNoise serves them from `staticfiles/`.
Run `manage.py collectstatic` if assets changed.

Put `DJANGO_DEBUG` back to `true` and remove the tunnel hostname when you are done.

---

## Troubleshooting

**`400 DisallowedHost`** — you reached the app on a hostname not in
`DJANGO_ALLOWED_HOSTS`. Only `localhost` and `127.0.0.1` are allowed by default.

**`503` or a connection failure in the browser** — usually a stale tunnel URL.
Quick-tunnel hostnames are single-use and never come back. Use
<http://127.0.0.1:8000>.

**`403 Forbidden` when signing in locally** — `DJANGO_DEBUG=false` turns on
`CSRF_COOKIE_SECURE`, so the cookie is not sent over plain HTTP. Either use HTTPS
through a tunnel, or set `DJANGO_DEBUG=true` for local work.

**"Too many failed sign-in attempts"** — the rate limiter, not a wrong password.
Ten failures per account or thirty per IP in fifteen minutes. Wait it out, or clear
the `sign_in_throttle` table.

**Several servers fighting over port 8000** — Django's auto-reloader spawns a child
process that can outlive its parent. Check with `netstat -ano | findstr :8000`;
there should be exactly one `LISTENING` line. Kill strays with:

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -like '*manage.py*runserver*' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

**Password authentication failed against Postgres** — the Neon role password was
rotated. Run `neon env pull` and restart the server.

---

## Forgotten owner password

Django stores only a hash, so no password can be read back. Generate a one-time
reset link and open it in a browser:

```powershell
.\.venv\Scripts\python.exe -c "import os,django; os.environ.setdefault('DJANGO_SETTINGS_MODULE','fleet.settings'); django.setup(); from django.contrib.auth import get_user_model as g; from django.contrib.auth.tokens import default_token_generator as t; from django.utils.http import urlsafe_base64_encode as e; from django.utils.encoding import force_bytes as f; u=g().objects.get(email='you@example.com'); print('http://127.0.0.1:8000/password-reset/%s/%s/' % (e(f(u.pk)), t.make_token(u)))"
```

Replace the email with the account's own. The link is valid for 72 hours and stops
working once the password changes. The server must be running to open it.

`manage.py changepassword <email>` also works, but it reports success against
whatever database that shell resolves — confirm afterwards that the login actually
changed rather than trusting the message.

No mail is sent in development: `EMAIL_BACKEND` is the console backend, so the
real "Forgot password?" flow prints its email into the server's terminal.
