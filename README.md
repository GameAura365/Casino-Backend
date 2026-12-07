# Agent-Managed User Credentials System Backend

A robust, production-ready backend built with **Python**, **Django**, **Django REST Framework (DRF)**, **Django Channels**, and a dedicated local **MySQL** instance.

This system implements an **Agent-Managed User Credentials Flow** where agents onboard end-users, generate temporary passwords, enforce mandatory first-login password changes via a custom security gate (`MustChangePasswordGate`), process public password reset requests, deliver instant real-time notifications over WebSockets, and manage user statuses.

---

## 👥 Roles & Responsibilities

1. **Agent (Admin-like Manager)**:
   - Onboards and manages downline users.
   - Generates and views secure temporary credentials (returned **ONCE** in the API response; only hashed in DB).
   - Receives instant real-time WebSocket notifications and in-app alerts when users request password resets.
   - Resets user passwords on-demand by generating new temporary passwords.
   - Activates and deactivates downline user accounts.
2. **User (End-User)**:
   - Logs in using the temporary credentials issued by their managing agent.
   - Constrained by `must_change_password = True` (all other user APIs return `HTTP 403 Forbidden`).
   - Changes password to a permanent strong password (`must_change_password` set to `False`).
   - Submits public forgot-password requests routed directly to their managing agent.

---

## 🔄 Core Flow Walkthrough

```
[Agent Panel]                                               [End User]
      │                                                         │
      │ 1. POST /api/agent/users/ (create user)                 │
      ├─────────────────────────────────────────────────────────┤ (Agent gives temp password to user)
      │    Returns random temporary password ONCE               │
      │    User saved with make_password & must_change=True     │
      │                                                         │
      │                                                         │ 2. POST /api/user/login/
      │                                                         ├───> Returns tokens + must_change_password=True
      │                                                         │
      │                                                         │ 3. User tries GET /api/user/profile/
      │                                                         ├───> HTTP 403: MustChangePasswordGate BLOCKS!
      │                                                         │
      │                                                         │ 4. POST /api/user/change-password/
      │                                                         ├───> Validates old != new, strong password
      │                                                         │     Sets must_change_password = False
      │                                                         │
      │                                                         │ 5. POST /api/user/forgot-password/
      │                                                         ├───> Public, throttled API
      │                                                         │     Generic success message (no user enumeration)
      │ 6. Real-time Notification pushed                        │
      │<────────────────────────────────────────────────────────┤
      │    WebSocket event sent to group: agent_<agent_id>      │
      │    Creates PasswordResetRequest(status=pending)         │
      │                                                         │
      │ 7. Agent opens request in panel                         │
      │    POST /api/agent/password-requests/<id>/reset/        │
      │    Generates new temp password, returns it ONCE,        │
      │    Sets user.must_change_password = True, marks DONE    │
      │                                                         │
      │ 8. Agent gives new temp password to user                │
      ├─────────────────────────────────────────────────────────┤
      │    User logs in and repeats steps 2-4                   │
      ▼                                                         ▼
```

---

## 📦 Tech Stack & Dependencies

- **Framework**: Django 5.x & Django REST Framework (DRF) 3.15+
- **Authentication**: `djangorestframework-simplejwt` (Role-embedded JWT claims)
- **Database**: Dedicated local MySQL (`127.0.0.1:3307`, database `gaming_db`)
- **Environment**: `python-decouple` / `python-dotenv`
- **Throttling & Security**: DRF ScopedRateThrottle & `django-ratelimit`
- **Real-Time WebSockets**: `daphne`, `channels`, and `channels-redis`
- **Password Hashing**: Django PBKDF2 with SHA-256 (600,000 iterations)

---

## ⚙️ Installation & Setup

### 1. Prerequisites
- Python 3.11 or 3.12
- Local MySQL server on port 3307 (config: `C:\gaming\mysql-gaming.ini`, data: `C:\gaming\mysql-data`)

### 2. Virtual Environment Setup
```powershell
# Windows PowerShell
python -m venv venv
.\venv\Scripts\Activate.ps1

# Linux / macOS
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env`. The backend uses a dedicated local MySQL instance; no doctor-platform credentials or remote host are used:
```env
SECRET_KEY=your-django-secret-key-here
DEBUG=False
ALLOWED_HOSTS=127.0.0.1,localhost

GAMING_DB_HOST=127.0.0.1
GAMING_DB_PORT=3307
GAMING_DB_NAME=gaming_db
GAMING_DB_USER=gaming_user
GAMING_DB_PASSWORD=your_local_mysql_password

JWT_SECRET_KEY=your-jwt-secret-key-here
```

### 5. Run Database Migrations
```bash
python manage.py makemigrations
python manage.py migrate
```

### 6. Create the First Agent (Management Command)
Use the included `createagent` management command to provision an agent account:
```bash
# Interactive mode (prompts for username, email, password):
python manage.py createagent

# Non-interactive CLI flag mode:
# Set AGENT_PASSWORD in your shell/.env first; never put a real password in docs or source.
python manage.py createagent --username agent_master --email agent@example.com --password "$AGENT_PASSWORD" --name "Master Agent" --phone "+919876543210" --no-input
```

### 7. Run the Server
```bash
# Recommended with a remote/shared MySQL (Hostinger):
# waitress reuses a fixed pool of threads, so Django's persistent database
# connections (CONN_MAX_AGE) are actually reused. `runserver` opens a new
# MySQL connection per request and can exhaust the host's
# max_connections_per_hour (500) within minutes.
python serve.py

# Wait for an exhausted hourly connection quota to reset, then start automatically:
# (PowerShell example)
$env:GAMING_SERVE_WAIT_DB='1'; python serve.py

# Daphne ASGI Server (supports HTTP & WebSockets):
daphne -b 127.0.0.1 -p 8000 config.asgi:application

# Django development server (local DB only; not for shared/remote MySQL):
python manage.py runserver 8000
```

---

## 📡 Complete API Reference

All responses follow a uniform JSON schema:
```json
{
  "success": true,
  "message": "Human-readable status message",
  "data": {}
}
```

### 🔐 1. Authentication Endpoints

| Method | Endpoint | Description | Auth Required |
|---|---|---|---|
| `POST` | `/api/agent/login/` | Agent login with username/email & password. Returns JWT tokens & profile. | Public (Throttled) |
| `POST` | `/api/user/login/` | User login. Returns JWT tokens and `must_change_password` flag. | Public (Throttled) |
| `POST` | `/api/user/change-password/` | Change password (`old_password`, `new_password`, `confirm_password`). Sets `must_change_password=False`. | Authenticated User |
| `POST` | `/api/user/forgot-password/` | Submit `identifier` (username/email). Creates pending reset request & alerts agent. Always returns generic success. | Public (Throttled) |

### 🛡️ 2. Agent Panel Endpoints (Agent JWT Required)

| Method | Endpoint | Description | Auth Required |
|---|---|---|---|
| `POST` | `/api/agent/users/` | Create a user under agent. Auto-generates random temporary password returned **ONCE**. | Authenticated Agent |
| `GET` | `/api/agent/users/` | List downline users with `?search=<query>` and `?page=<num>` pagination. | Authenticated Agent |
| `PATCH` | `/api/agent/users/<id>/status/` | Activate or deactivate downline user (`{"is_active": false}`). Deactivated users cannot log in. | Authenticated Agent |
| `GET` | `/api/agent/notifications/` | View agent notifications ordered newest first (`-created_at`). | Authenticated Agent |
| `GET` | `/api/agent/notifications/unread-count/` | Get total count of unread notifications for agent. | Authenticated Agent |
| `PATCH` | `/api/agent/notifications/<id>/read/` | Mark a specific notification as read. | Authenticated Agent |
| `GET` | `/api/agent/password-requests/` | List downline password reset requests. Filterable with `?status=pending`. | Authenticated Agent |
| `POST` | `/api/agent/password-requests/<id>/reset/` | Generate new temporary password, return it **ONCE**, set `user.must_change_password=True`, mark request completed. | Authenticated Agent |

---

## 🔒 Security Architecture

1. **`MustChangePasswordGate`**:
   - Registered globally and in DRF permissions.
   - When `user.must_change_password == True`, immediately rejects any attempt to call protected endpoints (`HTTP 403 Forbidden`) with detail message: `"Password change required. You must change your temporary password before accessing any platform services."`
   - Only `/api/user/change-password/`, `/api/accounts/token/refresh/`, and logout are permitted.
2. **Strict Password Rules**:
   - Minimum 8 characters.
   - At least 1 uppercase letter, 1 lowercase letter, 1 number, and 1 special character.
   - New password cannot equal the previous password.
3. **Password Storage**:
   - Passwords are **never** logged or stored in plain-text.
   - Encrypted with PBKDF2-SHA256 (`make_password`).
4. **Anti-Account Enumeration**:
   - `/api/user/forgot-password/` returns identical HTTP 200 responses whether the account exists or not.
5. **Cross-Agent Isolation**:
   - All agent queries filter by `user_profile.agent == request.user`. Agent B cannot view, modify, or reset Agent A's users (`HTTP 403 / 404`).

---

## 🔔 Real-Time WebSocket Notifications

When an end-user submits a forgot-password request, the managing agent receives an immediate WebSocket push without polling:

- **WebSocket URL**: `ws://127.0.0.1:8000/ws/notifications/?token=<agent_jwt_token>`
- **Channel Group**: `agent_<agent_id>`
- **Payload Example**:
```json
{
  "type": "notification.message",
  "notification": {
    "id": 14,
    "title": "Player Password Reset Request",
    "message": "Player 'John Doe' (player_johndoe) has requested a password reset.",
    "event_type": "PASSWORD_RESET_REQUEST",
    "category": "ACCOUNT",
    "data": {
      "reference_id": "3",
      "request_id": 3,
      "user_id": 10,
      "username": "player_johndoe"
    },
    "created_at": "2026-11-20T07:15:00Z"
  }
}
```

---

## 🧪 Testing & Verification

Run the comprehensive automated test suite covering all 10 steps of the credentials lifecycle:

```bash
# Run credentials flow test
python manage.py test apps.accounts.tests_credentials_flow

# Run entire backend test suite (218 passing tests)
python manage.py test
```

---

## 📮 Postman Collection

Import `AgentCredentialsSystem_postman_collection.json` into Postman. It contains pre-configured requests, environment variables, and automatic token propagation test scripts for all 12 endpoints.
