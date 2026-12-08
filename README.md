# Gaming Platform Backend

Django 5.1 / DRF backend for the casino-style gaming platform: Dragon Tiger,
Andhra Bhar, Lucky 7, Teen Patti, Rummy and Satta Matka, plus wallet/ledger,
agent commission, admin panels and real-time notifications.

> This README is the entry point. Deep dives live in
> [`DOCUMENTATION.md`](DOCUMENTATION.md) and
> [`API_DOCUMENTATION.md`](API_DOCUMENTATION.md); operational procedures live
> in [`docs/operations.md`](docs/operations.md).

## Architecture at a glance

```
config/              Django project (settings, urls, wsgi/asgi)
apps/
  accounts/          Canonical User model, auth, role helpers
  agents/            Agent profiles, downline isolation, commissions, support
  users/             Player facade, admin/agent management facades
  wallets/           Wallet + append-only WalletTransaction ledger (canonical)
  wallet/            Legacy facade re-exporting apps.wallets
  games/
    dragon_tiger/    Round engine, bets, sync, settlement
    andhra_bhar/     Card game engine
    lucky_7/         Round engine
    teenpatti/       Multiplayer table engine
    rummy/           Table/wallet endpoints
    matka/           Markets, results, bets, settlements (featured market)
  game_sessions/     Generic session + coin settlement engine
  rooms/             Rooms, matches, hero banners
  matches/           Legacy matchmaking stub
  transactions/      Legacy transaction stub
  notifications/     In-app notifications + WebSocket consumers
core/                Shared exceptions, permissions, pagination, utils
serve.py             Waitress entrypoint (use this in production)
```

Money is always stored as `DecimalField` and mutated through
`apps.wallets.services.WalletService` inside `transaction.atomic` blocks.
`apps.agents.commission_service.AgentCommissionService` splits winning payouts
between the player, the managing agent and the house.

## Setup

### 1. Prerequisites

- Python 3.11+
- MySQL 8+ / MariaDB 10.6+ (local for development, Hostinger for production)

### 2. Virtual environment

```powershell
# Windows PowerShell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

```bash
# Linux / macOS
python3 -m venv venv
source venv/bin/activate
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
# or, for an exact reproducible environment:
pip install -r requirements.lock.txt
```

### 4. Configure environment

Copy `.env.example` to `.env` and fill it in. Generate secrets with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

Key variables:

| Variable | Purpose |
|----------|---------|
| `GAMING_ENV` | `production` (default for wsgi/asgi) or `development` |
| `SECRET_KEY` | Django secret. Required and strong in production |
| `JWT_SECRET_KEY` | SimpleJWT signing key. Required and strong in production |
| `ALLOWED_HOSTS` | Comma-separated hostnames serving the API |
| `CORS_ALLOWED_ORIGINS` | Exact panel origins |
| `GAMING_DB_*` | MySQL host/port/name/user/password |
| `REDIS_URL` | Channel layer (notifications) |

`config/settings/production.py` **fails fast** when secrets are missing,
shorter than 32 characters, or still contain example placeholders such as
`insecure`. `config/settings/development.py` keeps `DEBUG` off unless
`GAMING_DEBUG=true` is set explicitly.

### 5. Migrate and seed

```bash
python manage.py migrate
python manage.py seed_all
```

Demo accounts are created by `seed_all` using `SEED_*` passwords from `.env`.
Never ship demo credentials to production.

### 6. Run

Use Waitress for anything that talks to a shared/remote MySQL:

```bash
python serve.py
# wait for an exhausted hourly connection quota, then start:
$env:GAMING_SERVE_WAIT_DB='1'; python serve.py
```

`manage.py runserver` opens a MySQL connection per request and will exhaust
Hostinger's `max_connections_per_hour` (500). Daphne (`daphne config.asgi:application`)
is only needed when WebSocket support must be served locally.

## Security model

- DRF defaults deny by default: `IsAuthenticated` + `MustChangePasswordGate`.
- Role checks use `apps.accounts.permissions` (`IsAdminRole`,
  `IsAdminOrManagerRole`, `IsAgentRole`, `IsAgentOrAdmin`).
- Wallet owners are always derived from the JWT. No endpoint accepts a
  username/mobile/agent ID to act on another account.
- Game-session settle/complete/cancel and Matka declare/void are restricted to
  admin/manager (or the trusted engine principal).
- 500 responses never echo exception text; details are logged server-side.
- Rate limits are scoped per endpoint group (login, forgot-password,
  wallet balance, etc.). See `REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']`.

## Tests

```powershell
$env:RUN_MAIN='true'
.\venv\Scripts\python.exe manage.py test --settings=config.settings.test --noinput
```

Local development DB used by the suite: MySQL at `127.0.0.1:3307`
(`gaming_db`, user `root`, empty password). Override with `GAMING_DB_*`.

Run schema checks before committing:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
```

CI (`.github/workflows/ci.yml`) runs both plus the test suite and `pip-audit`.

## Operations

See [`docs/operations.md`](docs/operations.md) for backup/restore, migration
safety, connection-quota handling and incident procedures.
