# Complete Technical Documentation: Multiplayer Coin-Based Gaming Platform Backend

---

## 1. Executive Summary & Architecture Overview

This project is a high-performance, modular backend developed for a **Coin-Based Multiplayer Gaming Platform** (such as Ludo, Rummy, Teen Patti, Poker, Color Prediction, etc.). 

The backend is built with:
- **Language**: Python 3.12
- **Framework**: Django 5.1 & Django REST Framework (DRF) 3.17
- **Database**: Dedicated local MySQL instance on `127.0.0.1:3307` (`gaming_db`) — no remote/doctor credentials
- **Authentication**: JWT (JSON Web Tokens via SimpleJWT)
- **Architecture**: Modular Domain-Driven Design (apps organized cleanly inside `apps/`)

### High-Level Folder Structure
```text
c:\gaming\backendgaming\
│
├── config/                      # Canonical Django project (used by manage.py/asgi/wsgi)
│   ├── settings/                # Environment-based settings package (base/development/etc.)
│   ├── urls.py                  # Master routing & JWT endpoints
│   ├── api_v1_urls.py           # v1 API routes
│   ├── api_v2_urls.py           # v2 API routes
│   ├── asgi.py                  # ASGI entrypoint for WebSockets / Channels
│   └── wsgi.py                  # WSGI entrypoint for HTTP
│
├── core/                        # Legacy compatibility root (kept for older imports only)
│
├── apps/                        # Modular domain applications
│   ├── accounts/                # Custom User (ADMIN, AGENT, USER), UserProfile, Auth, Roles
│   ├── agents/                  # Agent network, hierarchy, commission tracking
│   ├── wallets/                 # Coin wallets, purchase/withdraw requests & ledger
│   ├── wallet/                  # Thin compatibility facade over apps/wallets
│   ├── transactions/            # Financial transaction ledger & audit trail
│   ├── games/                   # Game definitions, rule sets & settlement services
│   ├── rooms/                   # Game lobbies, tables, entry fees & matchmaking
│   ├── game_sessions/           # Live session state, player bets, rankings & settlements
│   ├── notifications/           # In-app alerts and transaction notifications
│   └── users/                   # Thin v1 compatibility layer over accounts/wallets
│
├── static/                      # Static assets directory
├── media/                       # Uploaded media (user avatars, game icons)
├── templates/                   # HTML templates directory
├── venv/                        # Python virtual environment (Python 3.12)
├── .env                         # Secret environment variables (DB, keys, CORS)
├── .env.example                 # Example template for environment variables
├── .gitignore                   # Version control ignore rules
├── requirements.txt             # Locked project dependencies
├── README.md                    # Quickstart guide
└── manage.py                    # Django command-line runner
```

---

## 2. Environment & Dependency Setup

### 2.1 Dependencies (`requirements.txt`)
- `Django`: Web framework core.
- `djangorestframework`: REST API framework.
- `djangorestframework-simplejwt`: Access and refresh token generation, rotation, and validation.
- `django-cors-headers`: Cross-Origin Resource Sharing for React/Vue/Flutter/Mobile frontends.
- `python-dotenv`: Automated loading of `.env` configuration.
- `pymysql` & `cryptography`: pure-Python MySQL driver for the dedicated local MySQL instance.
- `django-filter`: Query-parameter filtering for DRF listing endpoints.
- `Pillow`: Image validation and processing for user avatars and game logos.

### 2.2 Environment Variables (`.env`)
```ini
# Django Security
SECRET_KEY=django-insecure-gaming-platform-super-secret-key-change-in-production-123456
DEBUG=True
ALLOWED_HOSTS=127.0.0.1,localhost

# Local MySQL for gaming (dedicated instance; no doctor credentials)
GAMING_DB_HOST=127.0.0.1
GAMING_DB_PORT=3307
GAMING_DB_NAME=gaming_db
GAMING_DB_USER=gaming_user
GAMING_DB_PASSWORD=your_local_mysql_password

# CORS Whitelist (Frontend Origins)
CORS_ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173,http://127.0.0.1:5173

# JWT Token Expiration
JWT_SECRET_KEY=jwt-secret-gaming-coin-platform-key-change-in-production
ACCESS_TOKEN_LIFETIME_MINUTES=60
REFRESH_TOKEN_LIFETIME_DAYS=7
```

---

## 3. Database Architecture & Entity Relationships

```mermaid
erDiagram
    User ||--|| UserProfile : "has (role=USER)"
    User ||--|| AgentProfile : "has (role=AGENT)"
    User ||--|| Wallet : "owns (1-to-1 balance)"
    User ||--o{ Transaction : "records"
    User ||--o{ Notification : "receives"
    User ||--o{ TopUpOrder : "orders"
    User ||--o{ WithdrawalRequest : "submits"
    AgentProfile ||--o{ AgentProfile : "parent / downline tree"
    Game ||--o{ Room : "hosts"
    Room ||--o{ GameSession : "runs"
    GameSession ||--o{ SessionParticipant : "contains"
    User ||--o{ SessionParticipant : "participates"
```

### 3.1 Accounts App (`apps/accounts`)
1. **`User` Model** (Extends `AbstractUser`):
   - `id`: Auto-incrementing primary key.
   - `name`: Full legal / display name (`CharField`).
   - `username`: Unique username (`CharField`).
   - `email`: Unique email address (`EmailField`).
   - `phone`: Unique mobile phone number (`CharField`).
   - `password`: Salted and hashed using PBKDF2/SHA256.
   - `role`: Choices `ADMIN`, `AGENT`, `USER` (Default: `USER`).
   - `is_active`: Account status flag (`BooleanField`, Default: `True`).
   - `is_verified`: KYC / phone verification flag (`BooleanField`, Default: `False`).
   - `created_at` / `updated_at`: Timestamps.
2. **`UserProfile` Model**:
   - `user`: 1-to-1 relationship with `User`.
   - `avatar`: Profile picture upload path (`profiles/avatars/`).
   - `date_of_birth`: Optional date field.
   - `city` / `state`: Location details.
   - `kyc_status`: Choices `PENDING`, `SUBMITTED`, `VERIFIED`, `REJECTED`.
   - `bio`: Short player bio.

### 3.2 Wallets App (`apps/wallets`)
The platform implements a **three-tier coin economy**:
1. **`main_coins`**: Coins directly purchased/deposited by the user (non-withdrawable, used for entering games).
2. **`winning_coins`**: Coins won from playing games (withdrawable to bank account/UPI).
3. **`bonus_coins`**: Free promotional or referral coins given to the player.
4. **`is_locked`**: Security flag to prevent coin spending during disputes or fraud investigations.
- Property `total_balance`: Sum of `main_coins + winning_coins + bonus_coins`.

### 3.3 Transactions App (`apps/transactions`)
Every financial modification is logged into an immutable ledger:
- `tx_id`: UUID4 unique transaction identifier.
- `user`: Foreign key to `User`.
- `tx_type`: `DEPOSIT`, `WITHDRAWAL`, `GAME_BET`, `GAME_WIN`, `AGENT_TRANSFER`, `BONUS`, `REFUND`.
- `amount`: Decimal coin amount.
- `status`: `PENDING`, `SUCCESS`, `FAILED`.
- `description`: Narrative description of the transaction.
- `created_at`: Indexed timestamp for transaction history.

### 3.4 Agents App (`apps/agents`) - Admin & Agent Management Module
Supports full multi-tier agent hierarchy, admin oversight, and downline user onboarding:
- `user`: 1-to-1 link to `User` (where `role='AGENT'`).
- `agent_code`: Unique code (e.g. `AG00018F3B`) given to players for referrals.
- `parent_agent`: Self-referential foreign key for hierarchical master agent / sub-agent trees.
- `commission_percentage`: Commission percentage on player game volume or deposits.
- `total_commission_earned`: Cumulative commission metric.
- `notes`: Administrative notes regarding the agent.
- `is_active`: Agent activity toggle.
- `AgentService`: Dedicated service layer handling atomic agent creation, updating, activation/deactivation, downline user registration, and object permission isolation.

### 3.5 Games & Rooms Apps (`apps/games`, `apps/rooms`)
- **`Game`**: Defines available games (e.g., Ludo, Rummy, Poker, Teen Patti, Color Prediction). Includes title, slug, rules description, player constraints (`min_players`, `max_players`), and active status.
- **`Room`**: Represents a lobby/table for a specific game with an `entry_fee_coins`, `prize_pool_coins`, `max_players`, and status (`WAITING`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED`).

### 3.6 Game Sessions App (`apps/game_sessions`)
- **`GameSession`**: An instance of an active match in a room with start/end timestamps and match status.
- **`SessionParticipant`**: Links a `User` to a `GameSession`, tracking their `coins_bet`, finishing `rank`, `coins_won`, and boolean `is_winner`.

### 3.7 Coin Requests (handled by `apps/wallets`)
- **`CoinPurchaseRequest`**: Player requests coins through an agent/admin; approve/reject writes paired wallet ledger entries.
- **`CoinSellingRequest`**: Player withdraws coins through an agent/admin; submit reserves coins, approve consumes them, reject/cancel releases them.

### 3.8 Notifications App (`apps/notifications`)
- **`Notification`**: Direct user messaging for game invites, transaction credits/debits, and admin announcements.

---

## 4. Security & Permissions Architecture

### 4.1 Password Security
- Passwords are never stored in plain text.
- The `UserManager` implements `set_password()`, executing PBKDF2 with SHA-256 password hashing.
- Superuser creation mandates strong passwords and enforces admin role defaults.

### 4.2 Role-Based Permissions (`apps/accounts/permissions.py`)
- `IsAdminRole`: Grants access exclusively to users with `role='ADMIN'` or `is_superuser=True`.
- `IsAgentRole`: Grants access to users with `role='AGENT'`.
- `IsUserRole`: Grants access to regular players (`role='USER'`).
- `IsAgentOrAdmin`: Grants access to agents and administrators.
- `IsVerifiedUser`: Ensures `is_verified=True` before accessing sensitive features (such as game entry or withdrawals).
- `IsOwnerOrAdmin`: Object-level check ensuring users can only view/modify their own records.

### 4.3 Automated Entity Provisioning via Signals (`apps/accounts/signals.py`)
When a new user is saved (`post_save`):
1. A **`Wallet`** is automatically initialized with `0.00` coins (or starter bonus).
2. If `role == USER`, a **`UserProfile`** is automatically attached.
3. If `role == AGENT`, a unique `agent_code` is generated and an **`AgentProfile`** is attached.

---

## 5. API Endpoints Reference

### 5.1 System & Authentication
| Method | Endpoint | Description | Permission |
|---|---|---|---|
| `GET` | `/` or `/api/health/` | API status, version, and endpoints map | Anyone |
| `POST` | `/api/auth/token/` | Obtain JWT access + refresh tokens | Anyone |
| `POST` | `/api/auth/token/refresh/` | Refresh an expired access token | Anyone |
| `POST` | `/api/auth/token/verify/` | Validate token authenticity | Anyone |

### 5.2 Accounts
| Method | Endpoint | Description | Permission |
|---|---|---|---|
| `POST` | `/api/accounts/register/` | Register new user (auto-creates wallet & profile) | Anyone |
| `GET` | `/api/accounts/profile/` | View current user profile & balance | Authenticated |
| `PUT/PATCH` | `/api/accounts/profile/` | Update profile information | Authenticated |

### 5.3 Wallets & Ledger
| Method | Endpoint | Description | Permission |
|---|---|---|---|
| `GET` | `/api/wallets/me/` | Detailed breakdown of user coin balances | Authenticated |
| `GET` | `/api/transactions/history/` | Filterable transaction history for user | Authenticated |

### 5.4 Games, Rooms & Sessions
| Method | Endpoint | Description | Permission |
|---|---|---|---|
| `GET` | `/api/games/` | List all active games | Anyone |
| `GET` | `/api/rooms/` | List waiting game rooms / lobbies | Authenticated |
| `POST` | `/api/rooms/` | Create a new game room | Authenticated |
| `GET` | `/api/game-sessions/active/` | List currently running game sessions | Authenticated |

### 5.5 Coin Requests & Notifications
| Method | Endpoint | Description | Permission |
|---|---|---|---|
| `POST` | `/api/wallets/purchase-requests/` | Request coin purchase through an agent/admin | Authenticated player |
| `POST` | `/api/wallets/selling-requests/` | Request coin withdrawal; reserves coins | Authenticated player |
| `GET` | `/api/notifications/` | View in-app alerts and notifications | Authenticated |
| `GET` | `/api/agents/profile/` | View agent commission earnings & code | IsAgentRole |

---

## 6. How to Run & Operate the Project

### Step 1: Activate Virtual Environment
```powershell
Set-Location -Path "c:\gaming\backendgaming"
.\venv\Scripts\Activate.ps1
```

### Step 2: Start the Local MySQL Server
The dedicated instance uses `C:\gaming\mysql-gaming.ini` and stores its data in `C:\gaming\mysql-data`:
```powershell
Start-Process -FilePath 'C:\mydoctor\mysql\bin\mysqld.exe' -ArgumentList '--defaults-file=C:\gaming\mysql-gaming.ini' -WindowStyle Hidden
```

### Step 3: Run Migrations
```powershell
python manage.py migrate
```

### Step 4: Create Superuser (Admin)
```powershell
python manage.py createsuperuser
```

### Step 5: Start Development Server
```powershell
python manage.py runserver
```

---

## 7. Django Administration Portal
Navigate to `http://127.0.0.1:8000/admin/`.
From the admin panel, administrators can:
- Review and verify player accounts and KYC submissions.
- Lock or credit user wallets.
- Monitor live transactions and filter by transaction type.
- Add and configure games and entry fee limits.
- Approve or reject fiat top-ups and coin withdrawal requests.

