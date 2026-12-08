# Operations Runbook

Production database: shared Hostinger MariaDB. There is exactly **one**
database and one backend instance; the panels all talk to it.

## Serving

- Always run `python serve.py` (Waitress, fixed worker pool). Do **not** run
  `manage.py runserver` against the shared database.
- Run a single backend instance. Every extra instance multiplies the
  connections consumed by the per-user hourly quota.
- Optional environment variables:
  - `GAMING_SERVE_HOST` (default `127.0.0.1`)
  - `GAMING_SERVE_PORT` (default `8000`)
  - `GAMING_SERVE_THREADS` (default `4`)
  - `GAMING_SERVE_WAIT_DB=1` + `GAMING_SERVE_WAIT_DB_INTERVAL` to wait out an
    exhausted connection quota before binding the port.

## Connection-quota incidents (`ERROR 1226`)

Symptom: every API call fails with `User '...' has exceeded the
'max_connections_per_hour' resource`.

1. Stop every backend process (including `runserver` and any router
   reloaders).
2. Wait for the quota window to reset (Hostinger counts per hour).
3. Start a single `serve.py` process. Use
   `GAMING_SERVE_WAIT_DB=1` to auto-start after the quota resets.
4. Confirm only one process holds connections:
   `SHOW PROCESSLIST;` should show a handful of long-lived connections, not
   hundreds of short ones.

## Secrets

- `SECRET_KEY` and `JWT_SECRET_KEY` are independent random values of at least
  32 characters. Production refuses to boot when either is missing, too short,
  or still contains an example placeholder (`insecure`, `change_me`, ...).
- Rotating `JWT_SECRET_KEY` invalidates all access/refresh tokens; users must
  log in again. Rotate during a low-traffic window.
- Rotating `SECRET_KEY` invalidates Django sessions and password-reset links.

## Migrations

Schema changes ship as Django migrations. Before applying them to production:

1. Take a fresh database dump:
   `mysqldump -h HOST -u USER -p DATABASE > backup_YYYYMMDD.sql`
2. Run `python manage.py migrate --plan` and review it.
3. Apply `python manage.py migrate` during a low-traffic window.
4. Run `python manage.py check` and a smoke test of login, wallet balance and
   one game round.

The `matka` and `dragon_tiger` migrations that add uniqueness constraints
include data-normalisation steps:

- blank Matka idempotency keys become `NULL`;
- duplicate `(market, result_date)` Matka results keep the newest row;
- duplicate Dragon Tiger `client_request_id` values keep the earliest bet and
  clear the key on retries.

They still require a recent backup. If a unique constraint fails, the
transaction rolls back; fix the duplicates and re-run the migration.

Do not edit `WalletTransaction` rows in place. The ledger is append-only;
corrections are compensating entries (see Matka settlement void).

## Backups and restore

- Take a full dump before every deployment that includes migrations.
- Test restore monthly into a scratch database:
  `mysql -h 127.0.0.1 -u root -p scratch_db < backup_YYYYMMDD.sql`
- Keep at least 7 daily dumps and 4 weekly dumps off the Hostinger account.
- A restore drill is not complete until `python manage.py check` passes against
  the restored copy.

## Deploy checklist

1. `pip install -r requirements.lock.txt`
2. Update `.env` (secrets, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`).
3. `python manage.py check`
4. `python manage.py migrate --plan` then `python manage.py migrate`
5. Restart the single `serve.py` process.
6. Smoke test: admin login, user login, wallet balance, featured Matka market,
   one Dragon Tiger round.
7. Tail the server log for 500s and 1226 errors for 10 minutes.

## Media

In production `DEBUG=False`, so Django does not serve `/media/`. Serve uploaded
files through the web server with authentication, or move them to private
object storage with expiring URLs. Enforce size/type limits at the web-server
or storage layer.
