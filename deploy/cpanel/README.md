# Deploying to cPanel shared hosting (over SSH)

`deploy.sh` runs **on your own computer** and talks to the server with your normal SSH setup (port from
`deploy.env`, e.g. 3052). Your private key and its passphrase never leave your machine and are never written to a
file: `ssh` asks for the passphrase itself, once per session (the connection is reused for every step).

You need locally: `bash`, `ssh`, `rsync`, `node` (22+) and `python3`. On Windows use WSL or Git Bash with rsync.

## What the host must offer

| Needed | Where in cPanel |
| --- | --- |
| SSH access | *Security > SSH Access* (enabled on your plan; port 3052 here) |
| Python 3.10+ | *Software > Setup Python App* |
| MySQL / MariaDB | *Databases > MySQL Databases* |
| Free SSL for your domain | *Security > SSL/TLS Status* (AutoSSL) |

If there is no "Setup Python App", the API cannot run on this plan: put the frontend here (`./deploy.sh frontend`)
and the API on a small VPS / Render / Railway instead.

## One-time setup in cPanel (browser)

1. **MySQL Databases:** create a database, create a user with a strong password, and add the user to the database with
   **All privileges**. Note the three names (cPanel prefixes them with your account name).
2. **Setup Python App > Create Application:**
   - Python version: the newest 3.x offered (3.10 or newer)
   - Application root: `propertycrm_api`  (must equal `APP_DIR` in `deploy.env`)
   - Application URL: your domain, with `/api` at the end
   - Application startup file: `passenger_wsgi.py`  — Application Entry point: `application`
   - Create it, then copy the "Enter to the virtual environment" command shown at the top of the app page. Its path
     is your `VENV_ACTIVATE`, for example `$HOME/virtualenv/propertycrm_api/3.11/bin/activate`.

## On your computer

```bash
cp deploy/cpanel/deploy.env.example deploy/cpanel/deploy.env     # git-ignored; fill in host, user, domain, VENV_ACTIVATE
./deploy/cpanel/deploy.sh check        # SSH login + what the server offers
./deploy/cpanel/deploy.sh init-env     # writes the server .env: generates the secrets, asks for the DB name/user/password
./deploy/cpanel/deploy.sh backend      # uploads the API, installs packages in the virtualenv, restarts it
./deploy/cpanel/deploy.sh migrate      # creates the database tables
./deploy/cpanel/deploy.sh admin        # creates the platform owner (asks for name, e-mail, mobile, then a password)
./deploy/cpanel/deploy.sh frontend     # builds + uploads the web app, adds HTTPS / SPA rules to public_html/.htaccess
./deploy/cpanel/deploy.sh health       # https://<domain>/ and /api/v1/health
```

Later updates: `./deploy/cpanel/deploy.sh all` (frontend + backend + migrate + restart). `DRY_RUN=1` shows what any
command would do without doing it. Then sign in as the platform owner and create the first organisation
(Tenants > Add), as described in `docs/DEPLOYMENT.md`.

## What gets created on the server

- `~/public_html/` — the built web app (`index.html`, `assets/`, `images/`) and the rules block in `.htaccess`
  (original saved once as `.htaccess.bak-propertycrm`; the block between the `propertycrm` markers is replaced on each run).
- `~/propertycrm_api/` — the API code, `passenger_wsgi.py`, `.env` (mode 600, never uploaded by `backend`).

## Things to know

- **Back up `~/propertycrm_api/.env`.** `FIELD_ENCRYPTION_KEY` and `INDEX_PEPPER` protect personal data and the lookup
  indexes in the database; if they are lost or regenerated, existing data cannot be read or found. `init-env` refuses
  to overwrite an existing `.env` unless you pass `--force`.
- **Database TLS:** shared-hosting MySQL runs on the same machine with no certificate, so the template uses
  `DB_SSL_MODE=preferred` (the app's production check only rejects `disabled`).
- **MariaDB:** the template sets `DB_STATEMENT_TIMEOUT_MS=0` because MariaDB lacks MySQL's `MAX_EXECUTION_TIME`. The
  migrations and the test-suite have been run on SQLite and MySQL dialect rendering, not on MariaDB itself, so watch the
  output of `migrate` on the first run.
- **Rate limiting** is per process (no Redis on shared hosting), so limits are per worker.
- **Logs:** if the site shows a 500, look at `~/propertycrm_api/stderr.log` (and cPanel > Metrics > Errors).
  `deploy.sh restart` reloads the API; changing `.env` needs a restart.
- **Sub-folder install** (e.g. `example.com/crm`) is not covered: the web app calls `/api/v1` on the same domain.
  Use the domain root or a subdomain.
