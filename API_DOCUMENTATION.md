# Gaming Platform — Complete API Reference & Usage Guide

Comprehensive reference of every REST and WebSocket API exposed by the Django backend (`C:\gaming\backendgaming`), explaining **what each API does**, **why it exists**, and **where it is used** across the four frontend portals and backend services.

## 1. Platform Portals & Architecture

| Component | Workspace Path | Default Local Origin / Entry | Purpose |
| :--- | :--- | :--- | :--- |
| **Backend API & ASGI** | `C:\gaming\backendgaming` | `http://127.0.0.1:8000` / `ws://127.0.0.1:8000` | Django 5.1 + DRF + Channels modular monolith connected to MySQL (`GAMING_DB_*`) |
| **User Portal** | `C:\gaming\usergaming` | `http://localhost:3000` | Player dashboard, wallet requests, Live Matka, Dragon Tiger, Lucky 7, Andar Bahar, Teen Patti, Rummy |
| **Admin Portal** | `C:\gaming\admingaming` | `http://localhost:5173` | Platform admin console: Users, Agency, Casino, Live Rounds, Matka, Match Rooms, CMS Banners, Support, Notifications |
| **Agent Portal** | `C:\gaming\agentgaming\Gaming-Agent` | `http://localhost:5174` | Agent/Master portal: downline player onboarding, coin distribution, commissions, support tickets |
| **Casino Manager Portal** | `C:\gaming\casino-manager` | `http://localhost:5175` | Live operations console: game coin limits, game enable/disable, admin rooms, live countdowns & result declaration |

### Standard Conventions

- **Authentication**: Bearer JWT tokens (`Authorization: Bearer <access_token>`) issued via `/api/auth/token/` or role-specific login endpoints (`/api/admin/login/`, `/api/agent/login/`, `/api/user/login/`, `/api/casino-manager/login/`).
- **Response Envelope**: Standard JSON responses use `{ "success": bool, "message": str, "data": ..., "errors": ... }`. Password-reset/temporary accounts enforce `MustChangePasswordGate` until password change is completed.
- **Security & Logging**: All requests pass through `RequestLoggingMiddleware` (sensitive keys masked) and DRF rate throttles (`anon: 500/day`, `user: 2000/day`, login/wallet scoped throttles).

## 2. Table of Contents

- [01. Health, Root Discovery & JWT Auth](#01-health-root-discovery--jwt-auth) (8 endpoints)
- [02. Accounts, Auth, Profiles & Casino Managers](#02-accounts-auth-profiles--casino-managers) (37 endpoints)
- [03. Agents, Downlines, Coin Requests, Commissions & Support](#03-agents-downlines-coin-requests-commissions--support) (102 endpoints)
- [04. Wallets, Coin Purchase/Selling & Transactions](#04-wallets-coin-purchaseselling--transactions) (36 endpoints)
- [05. In-App Notifications](#05-in-app-notifications) (10 endpoints)
- [06. Casino Catalog, Casino Manager & Live Engine Controls](#06-casino-catalog-casino-manager--live-engine-controls) (26 endpoints)
- [07. Game Rooms, Matchmaking & CMS Banners](#07-game-rooms-matchmaking--cms-banners) (48 endpoints)
- [08. Satta Matka](#08-satta-matka) (18 endpoints)
- [09. Dragon Tiger Casino](#09-dragon-tiger-casino) (11 endpoints)
- [10. Lucky 7](#10-lucky-7) (4 endpoints)
- [11. Andar Bahar](#11-andar-bahar) (4 endpoints)
- [12. Teen Patti](#12-teen-patti) (15 endpoints)
- [13. Rummy](#13-rummy) (25 endpoints)
- [14. Game Sessions & Audit](#14-game-sessions--audit) (11 endpoints)
- [15. Versioned `/api/v1/...` Domain Routes](#15-versioned-apiv1-domain-routes) (80 endpoints)
- [16. WebSocket Real-Time Channels (`ws://`)](#16-websocket-real-time-channels-ws)

## 01. Health, Root Discovery & JWT Auth

- **Why we use this group**: Platform health checks, JWT token issue/refresh/verification, and API v2 discovery.
- **Where used overall**: Used at app startup, proxy health monitoring, and automatic JWT token refresh across **all portals**.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/` | AllowAny | Platform health check and discovery endpoint. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/auth/login/` | AllowAny | 3. User Login Authenticates regular players/users (role=USER). Returns JWT access & refresh tokens along with must_change_password security flag. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/auth/seamless-token/` | IsAuthenticated, IsUserRole, MustChangePasswordGate | Upgrades an already-authenticated player session to a real SimpleJWT token. Tokens are only ever minted for the authenticated account itself: anonymous requests | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/auth/token/` | IsAuthenticated | Takes a set of user credentials and returns an access and refresh JSON web token pair to prove the authentication of those credentials. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/auth/token/refresh/` | IsAuthenticated | Takes a refresh type JSON web token and returns an access type JSON web token if the refresh token is valid. | **Admin Portal (admingaming)**: `admingaming\src\services\authService.ts`<br>**Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\authService.ts`<br>**User Portal (usergaming)**: `usergaming\src\services\tokenService.ts` |
| `POST` | `/api/auth/token/verify/` | IsAuthenticated | Takes a token and indicates if it is valid. This view provides no information about a token's fitness for a particular use. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/health/` | AllowAny | Platform health check and discovery endpoint. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/v2/` | AllowAny | v2_status_view endpoint (`/api/v2/`). | User Portal / Backend API (REST / test suite) |

## 02. Accounts, Auth, Profiles & Casino Managers

- **Why we use this group**: Role-based login (Admin, User, Casino Manager), registration, profiles, password reset/change, and Admin management of users and Casino Managers.
- **Where used overall**: Powers login screens, password change enforcement (`must_change_password`), user listing/status toggles in **Admin Portal**, **User Portal**, and **Casino Manager Portal**.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/accounts/agents/<int:agent_id>/change-password/` | CanAdminManageAgent | Admin changes password for an Agent: Restricted exclusively to Platform Administrators. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/accounts/change-password/` | IsAuthenticated, IsUserRole | Allows an authenticated user to change their password (required when must_change_password=True). Requires old/temp password + ne | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/forgot-password/` | AllowAny | Public, throttled endpoint for end-users to submit a password reset request. Creates a pending PasswordResetRequest and notifies | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/login/admin/` | AllowAny | 5. Admin Login Authenticates administrators (role=ADMIN or superuser). Returns JWT access & refresh tokens. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/accounts/login/agent/` | AllowAny | 4. Agent Login Authenticates agents (role=AGENT). Returns JWT access & refresh tokens with agent commission metrics. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/accounts/login/user/` | AllowAny | 3. User Login Authenticates regular players/users (role=USER). Returns JWT access & refresh tokens along with must_change_password security flag. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/logout/` | IsAuthenticated | 8. Logout API Blacklists the supplied refresh token so it cannot be used again. Requires authentication. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/accounts/my-users/` | IsAgentRole | Bonus endpoint: Allows an Agent to view all players registered under their agency. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/accounts/password-requests/` | IsAuthenticated, IsAgentRole | Allows an authenticated Agent to view downline password reset requests. Supports ?status=pending (or other statuses) and pagin | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/password-requests/<int:request_id>/reject/` | IsAuthenticated, IsAgentRole | Allows an agent to reject a downline password reset request. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/password-requests/<int:request_id>/reset/` | IsAuthenticated, IsAgentRole | The agent opens a request and clicks "Generate new password". The system generates a new temporary password, retur | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/password/change/` | IsAuthenticated | Self Password Change Allows any authenticated user/agent/admin to change their own password. Requires old_password, new_password, confirm_new_password. | User Portal / Backend API (REST / test suite) |
| `GET`, `PUT`, `PATCH` | `/api/accounts/profile/` | IsAuthenticated, MustChangePasswordGate | 9. Get Profile (GET) 10. Update Profile (PUT / PATCH) Strictly restricted to the authenticated user's own profile. Blocked if must_change_password=True. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/register/agent/` | IsAdminRole | 2. Agent Registration (Admin-controlled) Restricted exclusively to Platform Administrators. Provisions a new agent account with commission settings and a unique | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/accounts/register/user/` | IsAgentOrAdmin | 1. User Registration (Agent-controlled) Restricted to authenticated Agents (or Admins). Automatically binds the newly registered user under the agent's agency. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/token/refresh/` | IsAuthenticated | 6 & 7. Refresh expired JWT access token using a valid refresh token. Wraps standard SimpleJWT response into uniform JSON structure. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/accounts/users/<int:user_id>/change-password/` | CanAgentManageUser | Agent changes password for a User: Restricted to the Agent managing the user (or Admin). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/admin/change-password/` | IsAuthenticated, IsAdminRole | Allows an authenticated Admin to change their own password. Requires old_password (or current_password) + new_password (and opt | **Admin Portal (admingaming)**: `admingaming\src\services\authService.ts` |
| `POST` | `/api/admin/login/` | AllowAny | 5. Admin Login Authenticates administrators (role=ADMIN or superuser). Returns JWT access & refresh tokens. | **Admin Portal (admingaming)**: `admingaming\src\services\authService.ts` |
| `GET`, `POST` | `/api/admin/managers/` | IsAdminRole | > list all Casino Managers POST /api/admin/managers/ -> onboard a new Casino Manager | **Admin Portal (admingaming)**: `admingaming\src\features\managers\services\managersService.ts` |
| `PATCH` | `/api/admin/managers/<str:manager_id>/status/` | IsAdminRole | > toggle manager active/inactive | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/admin/users/` | IsAdminRole | Platform Administrator: View and search all real players (role=USER). Supports search by username, name, phone, email and status filtering. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts`, `admingaming\src\services\mock\agencyService.ts` |
| `POST`, `PATCH` | `/api/admin/users/<int:user_id>/status/` | IsAdminRole | Platform Administrator: Block or unblock a player account. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST`, `PATCH` | `/api/admin/users/<int:user_id>/toggle-status/` | IsAdminRole | Platform Administrator: Block or unblock a player account. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/admin/users/create/` | IsAdminRole | Platform Administrator: Register a player directly from Admin Panel. API: POST /api/admin/users/ POST /api/admin/users/create/ Returns user details and plaintex | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET`, `POST` | `/api/user/buy-coins/` | AllowAny | Business flow 1, 2, 3, 5: - POST: Player submits a coin purchase request to their assigned agent. - GET: List coin purchase requests: - Player: views their own | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/user/change-password/` | IsAuthenticated, IsUserRole | Allows an authenticated user to change their password (required when must_change_password=True). Requires old/temp password + ne | **User Portal (usergaming)**: `usergaming\src\mocks\authService.ts` |
| `POST` | `/api/user/forgot-password/` | AllowAny | Public, throttled endpoint for end-users to submit a password reset request. Creates a pending PasswordResetRequest and notifies | **User Portal (usergaming)**: `usergaming\src\services\authService.ts` |
| `GET` | `/api/user/game-activity/` | AllowAny | Retrieves unified game activity, stakes paid, wins, and losses for the player. | **User Portal (usergaming)**: `usergaming\src\services\gameActivityService.ts` |
| `POST` | `/api/user/login/` | AllowAny | 3. User Login Authenticates regular players/users (role=USER). Returns JWT access & refresh tokens along with must_change_password security flag. | **User Portal (usergaming)**: `usergaming\src\mocks\authService.ts` |
| `GET`, `PUT`, `PATCH` | `/api/user/profile/` | IsAuthenticated, MustChangePasswordGate | 9. Get Profile (GET) 10. Update Profile (PUT / PATCH) Strictly restricted to the authenticated user's own profile. Blocked if must_change_password=True. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/user/register/` | IsAgentOrAdmin | 1. User Registration (Agent-controlled) Restricted to authenticated Agents (or Admins). Automatically binds the newly registered user under the agent's agency. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/user/seamless-token/` | IsAuthenticated, IsUserRole, MustChangePasswordGate | Upgrades an already-authenticated player session to a real SimpleJWT token. Tokens are only ever minted for the authenticated account itself: anonymous requests | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/user/sell-coins/` | AllowAny | Business flow 1, 2, 3, 5: - GET: List coin selling requests (Player sees own, Agent sees downline, Admin sees all). Supports filtering by ?status= and ?search=. | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/user/support-requests/` | AllowAny | List user's support requests POST /api/user/support-requests/ - Submit a support request (user name, mobile, subject) to manag | **User Portal (usergaming)**: `usergaming\src\pages\UserPanelPage\UserPanelPage.tsx` |
| `GET` | `/api/user/wallet/balance/` | AllowAny | 2. Get wallet balance API: Retrieves the user's coin wallet breakdown. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `POST` | `/api/users/login/` | AllowAny | 3. User Login Authenticates regular players/users (role=USER). Returns JWT access & refresh tokens along with must_change_password security flag. | User Portal / Backend API (REST / test suite) |

## 03. Agents, Downlines, Coin Requests, Commissions & Support

- **Why we use this group**: Multi-tier Agent onboarding, downline user registration, agent/user coin transfer approvals, commission calculation, and two-tier support tickets (User ↔ Agent and Agent ↔ Admin).
- **Where used overall**: Powers **Agent Portal** (`agentgaming`), **Admin Portal → Agency & Support** (`admingaming`), and **User Portal → Support / Auth**.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/admin/agent-password-requests/` | IsAdminRole | Admin functionality: View all Agent Forgot-Password Requests. API: GET /api/admin/agent-password-requests/ Filterable by status (PENDING, APPROVED, REJECTED, CO | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET` | `/api/admin/agent-password-requests/<int:request_id>/` | IsAdminRole | Admin functionality: View individual Agent Forgot-Password Request details. API: GET /api/admin/agent-password-requests/{id}/ | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/admin/agent-password-requests/<int:request_id>/approve/` | IsAdminRole | Admin functionality: Approve an Agent Forgot-Password Request. API: POST /api/admin/agent-password-requests/{id}/approve/ Generates temporary credentials, sets | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `POST` | `/api/admin/agent-password-requests/<int:request_id>/reject/` | IsAdminRole | Admin functionality: Reject an Agent Forgot-Password Request. API: POST /api/admin/agent-password-requests/{id}/reject/ Records rejection reason, notifies agent | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET`, `POST` | `/api/admin/agents/` | IsAdminRole | Admin functionalities 1 & 4: - GET: View all agents (searchable, filterable by status, paginated). - POST: Create a new agent account and provision AgentProfile | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET`, `PUT`, `PATCH` | `/api/admin/agents/<int:agent_id>/` | IsAdminRole | Admin functionalities 2 & 5: - GET: View individual agent details, metrics, and recent players. - PATCH / PUT: Update agent details, upline, notes, and admin po | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/admin/agents/<int:agent_id>/downline/` | IsAdminRole | Admin functionality: View all players/users onboarded by a specific agent. API: GET /api/admin/agents/{agent_id}/users/ GET /api/admin/agents/{agent_id}/downlin | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/admin/agents/<int:agent_id>/reset-password/` | IsAdminRole | Admin functionality: Directly reset an agent's password from admin panel. API: POST /api/admin/agents/{id}/reset-password/ Admin can supply optional new passwor | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PATCH` | `/api/admin/agents/<int:agent_id>/status/` | IsAdminRole | Admin functionality 3: Activate or deactivate an agent account. Deactivated agents are blocked from logging in and onboarding downline users. Protected: Accessi | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PATCH` | `/api/admin/agents/<int:agent_id>/toggle-status/` | IsAdminRole | Admin functionality 3: Activate or deactivate an agent account. Deactivated agents are blocked from logging in and onboarding downline users. Protected: Accessi | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET`, `PUT`, `PATCH` | `/api/admin/agents/<int:agent_id>/update/` | IsAdminRole | Admin functionalities 2 & 5: - GET: View individual agent details, metrics, and recent players. - PATCH / PUT: Update agent details, upline, notes, and admin po | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET` | `/api/admin/agents/<int:agent_id>/users/` | IsAdminRole | Admin functionality: View all players/users onboarded by a specific agent. API: GET /api/admin/agents/{agent_id}/users/ GET /api/admin/agents/{agent_id}/downlin | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET` | `/api/admin/agents/<str:agent_id>/users/` | IsAdminRole | Admin functionality: View all players/users onboarded by a specific agent. API: GET /api/admin/agents/{agent_id}/users/ GET /api/admin/agents/{agent_id}/downlin | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET`, `POST` | `/api/admin/agents/create/` | IsAdminRole | Admin functionalities 1 & 4: - GET: View all agents (searchable, filterable by status, paginated). - POST: Create a new agent account and provision AgentProfile | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET`, `POST` | `/api/admin/coin-requests/` | IsAgentOrAdmin | Business flow 1 & 2: - POST: Agent enters required coins and submits purchase request to Admin. - GET: List coin purchase requests (Admin views all pending/appr | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `POST` | `/api/admin/coin-requests/<str:request_id>/approve/` | IsAdminRole | Business flow 5 & 6: Admin approves pending request: - Atomically transfers coins to agent's wallet. - Writes immutable ledger entry with snapshot balances. - P | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `POST` | `/api/admin/coin-requests/<str:request_id>/approved/` | IsAdminRole | Business flow 5 & 6: Admin approves pending request: - Atomically transfers coins to agent's wallet. - Writes immutable ledger entry with snapshot balances. - P | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `POST` | `/api/admin/coin-requests/<str:request_id>/reject/` | IsAdminRole | Business flow 5 & 7: Admin rejects pending request: - Updates status to REJECTED with rejection reason. - No coins are credited to agent wallet. - Sends in-app | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `POST` | `/api/admin/coin-requests/<str:request_id>/rejected/` | IsAdminRole | Business flow 5 & 7: Admin rejects pending request: - Updates status to REJECTED with rejection reason. - No coins are credited to agent wallet. - Sends in-app | **Admin Portal (admingaming)**: `admingaming\src\services\mock\agencyService.ts` |
| `GET` | `/api/admin/commissions/` | IsAdminRole | Admin Commission Earnings Report: GET /api/admin/commissions/ Returns summary, per-user commission breakdown, per-game commission breakdown, and paginated commi | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/admin/support-requests/` | IsAuthenticated | Lists all support requests raised by Agents for Admin review. | **Admin Portal (admingaming)**: `admingaming\src\services\supportService.ts` |
| `POST`, `PATCH` | `/api/admin/support-requests/<str:ticket_id>/status/` | IsAuthenticated | Updates status (Pending, Resolved, Rejected) of an Agent support request. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/agent/admin-support-requests/` | IsAuthenticated | List support requests raised by this Agent to Admin POST /api/agent/admin-support-requests/ - Raise a new support reque | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\supportService.ts` |
| `POST` | `/api/agent/change-password/` | AllowAny | Agent First-Time Password Change & Mandatory Password Reset Completion. API: POST /api/agent/change-password/ Allows: 1. Agent using password_change_token from | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\authService.ts` |
| `GET`, `POST` | `/api/agent/coin-requests/` | IsAgentOrAdmin | Business flow 1 & 2: - POST: Agent enters required coins and submits purchase request to Admin. - GET: List coin purchase requests (Admin views all pending/appr | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\adminService.ts` |
| `GET` | `/api/agent/coin-requests/<str:request_id>/` | IsAgentOrAdmin | Business flow 4: View individual coin purchase request details with payment metadata and audit trail. - Admin: can view any request. - Agent: can only view thei | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agent/commissions/` | IsAgentRole | Agent Commission Earnings Report: GET /api/agent/commissions/ Returns summary, per-user commission breakdown, per-game commission breakdown, and paginated commi | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\commissionService.ts` |
| `POST` | `/api/agent/forgot-password/` | AllowAny | Agent functionality: Forgot Password Request. API: POST /api/agent/forgot-password/ Payload: {"username_or_phone": "..."} Creates AgentPasswordResetRequest, dis | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\authService.ts` |
| `POST` | `/api/agent/login/` | AllowAny | Agent functionality: Agent Login (Accepts username or phone number in single field). API: POST /api/agent/login/ and POST /api/agents/login/ Rate-limited: 10/mi | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\authService.ts` |
| `POST` | `/api/agent/logout/` | AllowAny | Agent functionality: Logout. API: POST /api/agent/logout/ Blacklists refresh token and revokes active session. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agent/me/` | IsAgentRole | Agent functionality 2: View own profile, commission percentage, earnings, and downline user count. Protected: Accessible ONLY by authenticated Agents. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agent/notifications/` | IsAuthenticated | Notification List endpoint (`/api/agent/notifications/`). | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\mocks\notificationService.ts`, `agentgaming\Gaming-Agent\src\services\notificationService.ts` |
| `DELETE` | `/api/agent/notifications/<int:notification_id>/` | IsAuthenticated | Notification Delete endpoint (`/api/agent/notifications/<int:notification_id>/`). | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agent/notifications/<int:notification_id>/read/` | IsAuthenticated | Notification Mark Read endpoint (`/api/agent/notifications/<int:notification_id>/read/`). | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\mocks\notificationService.ts` |
| `POST` | `/api/agent/notifications/mark-all-read/` | IsAuthenticated | Notification Mark All Read endpoint (`/api/agent/notifications/mark-all-read/`). | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\notificationService.ts` |
| `GET` | `/api/agent/notifications/unread-count/` | IsAuthenticated | Notification Unread Count endpoint (`/api/agent/notifications/unread-count/`). | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agent/password-requests/` | IsAuthenticated, IsAgentRole | Allows an authenticated Agent to view downline password reset requests. Supports ?status=pending (or other statuses) and pagin | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `POST` | `/api/agent/password-requests/<int:request_id>/reject/` | IsAuthenticated, IsAgentRole | Allows an agent to reject a downline password reset request. | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `POST` | `/api/agent/password-requests/<int:request_id>/reset/` | IsAuthenticated, IsAgentRole | The agent opens a request and clicks "Generate new password". The system generates a new temporary password, retur | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `GET` | `/api/agent/profile/` | IsAgentRole | Agent functionality 2: View own profile, commission percentage, earnings, and downline user count. Protected: Accessible ONLY by authenticated Agents. | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\authService.ts` |
| `POST` | `/api/agent/seamless-token/` | IsAuthenticated, IsAgentRole | Issues a fresh token for the authenticated agent only (never anonymously). | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\authService.ts` |
| `GET` | `/api/agent/support-requests/` | AllowAny | Lists support requests submitted by users managed by the Agent. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agent/support-requests/<str:ticket_id>/status/` | AllowAny | Updates the status (open, in_progress, resolved, closed) and optional note. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agent/user-coin-requests/` | AllowAny | Unified endpoint for Agent Portal to view all incoming user coin requests: - BUY requests (CoinPurchaseRequest: player buying coins from agent) - SELL requests | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\mocks\moneyRequestService.ts` |
| `POST` | `/api/agent/user-coin-requests/<str:request_id>/approve/` | IsAgentRole | Approves a player's buy/sell request through the guarded wallet services. Wallet mutations are never performed in the view: the services hold row locks, enforce | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\mocks\moneyRequestService.ts` |
| `POST` | `/api/agent/user-coin-requests/<str:request_id>/reject/` | IsAgentRole | Agent declines a player coin request (Buy or Sell): - BUY: Request rejected, no coins transferred. - SELL: Reserved coins released back to user available balanc | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\mocks\moneyRequestService.ts` |
| `GET`, `POST` | `/api/agent/users/` | IsAgentRole | Agent functionalities 1, 2, 3, 4, & 8: - GET: View all users belonging to this agent (Search by name, phone, email). - POST: Create an individual user linked to | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/agent/users/<int:user_id>/` | IsAgentRole | Agent functionalities 5, 6, & 8: - GET: View individual user details. - PATCH / PUT: Update permitted user details (name, phone, city, state, date_of_birth, bio | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `POST` | `/api/agent/users/<int:user_id>/change-password/` | IsAgentRole | Agent directly changes password for one of their downline players: POST /api/agent/users/<user_id>/change-password/ | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `POST` | `/api/agent/users/<int:user_id>/send-coins/` | IsAgentRole | Agent directly transfers coins to a downline player. Atomically debits the agent's wallet and credits the player's wallet. Both balances are updated and an audi | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `POST`, `PATCH` | `/api/agent/users/<int:user_id>/status/` | IsAgentRole | Agent functionality 7 & 8: Activate or deactivate users according to admin policy. Checks agent_profile.can_manage_user_status before applying status change. Pr | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agent/users/<int:user_id>/toggle-status/` | IsAgentRole | Agent functionality 7 & 8: Activate or deactivate users according to admin policy. Checks agent_profile.can_manage_user_status before applying status change. Pr | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `GET`, `POST` | `/api/agent/users/create/` | IsAgentRole | Agent functionalities 1, 2, 3, 4, & 8: - GET: View all users belonging to this agent (Search by name, phone, email). - POST: Create an individual user linked to | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `GET` | `/api/agent/wallet/balance/` | AllowAny | 2. Get wallet balance API: Retrieves the user's coin wallet breakdown. | **Agent Portal (agentgaming)**: `agentgaming\Gaming-Agent\src\services\userService.ts` |
| `GET`, `POST` | `/api/agents/admin-support-requests/` | IsAuthenticated | List support requests raised by this Agent to Admin POST /api/agent/admin-support-requests/ - Raise a new support reque | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET`, `POST` | `/api/agents/admin/` | IsAdminRole | Admin functionalities 1 & 4: - GET: View all agents (searchable, filterable by status, paginated). - POST: Create a new agent account and provision AgentProfile | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `PUT`, `PATCH` | `/api/agents/admin/<int:agent_id>/` | IsAdminRole | Admin functionalities 2 & 5: - GET: View individual agent details, metrics, and recent players. - PATCH / PUT: Update agent details, upline, notes, and admin po | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/agents/admin/<int:agent_id>/downline/` | IsAdminRole | Admin functionality: View all players/users onboarded by a specific agent. API: GET /api/admin/agents/{agent_id}/users/ GET /api/admin/agents/{agent_id}/downlin | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/agents/admin/<int:agent_id>/reset-password/` | IsAdminRole | Admin functionality: Directly reset an agent's password from admin panel. API: POST /api/admin/agents/{id}/reset-password/ Admin can supply optional new passwor | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PATCH` | `/api/agents/admin/<int:agent_id>/status/` | IsAdminRole | Admin functionality 3: Activate or deactivate an agent account. Deactivated agents are blocked from logging in and onboarding downline users. Protected: Accessi | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PATCH` | `/api/agents/admin/<int:agent_id>/toggle-status/` | IsAdminRole | Admin functionality 3: Activate or deactivate an agent account. Deactivated agents are blocked from logging in and onboarding downline users. Protected: Accessi | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `PUT`, `PATCH` | `/api/agents/admin/<int:agent_id>/update/` | IsAdminRole | Admin functionalities 2 & 5: - GET: View individual agent details, metrics, and recent players. - PATCH / PUT: Update agent details, upline, notes, and admin po | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/agents/admin/<int:agent_id>/users/` | IsAdminRole | Admin functionality: View all players/users onboarded by a specific agent. API: GET /api/admin/agents/{agent_id}/users/ GET /api/admin/agents/{agent_id}/downlin | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/agents/admin/create/` | IsAdminRole | Admin functionalities 1 & 4: - GET: View all agents (searchable, filterable by status, paginated). - POST: Create a new agent account and provision AgentProfile | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/agents/admin/password-requests/` | IsAdminRole | Admin functionality: View all Agent Forgot-Password Requests. API: GET /api/admin/agent-password-requests/ Filterable by status (PENDING, APPROVED, REJECTED, CO | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/agents/admin/password-requests/<int:request_id>/` | IsAdminRole | Admin functionality: View individual Agent Forgot-Password Request details. API: GET /api/admin/agent-password-requests/{id}/ | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/agents/admin/password-requests/<int:request_id>/approve/` | IsAdminRole | Admin functionality: Approve an Agent Forgot-Password Request. API: POST /api/admin/agent-password-requests/{id}/approve/ Generates temporary credentials, sets | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/agents/admin/password-requests/<int:request_id>/reject/` | IsAdminRole | Admin functionality: Reject an Agent Forgot-Password Request. API: POST /api/admin/agent-password-requests/{id}/reject/ Records rejection reason, notifies agent | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/agents/change-password/` | AllowAny | Agent First-Time Password Change & Mandatory Password Reset Completion. API: POST /api/agent/change-password/ Allows: 1. Agent using password_change_token from | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET`, `POST` | `/api/agents/coin-requests/` | IsAgentOrAdmin | Business flow 1 & 2: - POST: Agent enters required coins and submits purchase request to Admin. - GET: List coin purchase requests (Admin views all pending/appr | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/coin-requests/<str:request_id>/` | IsAgentOrAdmin | Business flow 4: View individual coin purchase request details with payment metadata and audit trail. - Admin: can view any request. - Agent: can only view thei | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/coin-requests/<str:request_id>/approve/` | IsAdminRole | Business flow 5 & 6: Admin approves pending request: - Atomically transfers coins to agent's wallet. - Writes immutable ledger entry with snapshot balances. - P | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/coin-requests/<str:request_id>/approved/` | IsAdminRole | Business flow 5 & 6: Admin approves pending request: - Atomically transfers coins to agent's wallet. - Writes immutable ledger entry with snapshot balances. - P | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/coin-requests/<str:request_id>/reject/` | IsAdminRole | Business flow 5 & 7: Admin rejects pending request: - Updates status to REJECTED with rejection reason. - No coins are credited to agent wallet. - Sends in-app | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/coin-requests/<str:request_id>/rejected/` | IsAdminRole | Business flow 5 & 7: Admin rejects pending request: - Updates status to REJECTED with rejection reason. - No coins are credited to agent wallet. - Sends in-app | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/commissions/` | IsAgentRole | Agent Commission Earnings Report: GET /api/agent/commissions/ Returns summary, per-user commission breakdown, per-game commission breakdown, and paginated commi | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/forgot-password/` | AllowAny | Agent functionality: Forgot Password Request. API: POST /api/agent/forgot-password/ Payload: {"username_or_phone": "..."} Creates AgentPasswordResetRequest, dis | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/login/` | AllowAny | Agent functionality: Agent Login (Accepts username or phone number in single field). API: POST /api/agent/login/ and POST /api/agents/login/ Rate-limited: 10/mi | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/logout/` | AllowAny | Agent functionality: Logout. API: POST /api/agent/logout/ Blacklists refresh token and revokes active session. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/me/` | IsAgentRole | Agent functionality 2: View own profile, commission percentage, earnings, and downline user count. Protected: Accessible ONLY by authenticated Agents. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET`, `POST` | `/api/agents/my-users/` | IsAgentRole | Agent functionalities 1, 2, 3, 4, & 8: - GET: View all users belonging to this agent (Search by name, phone, email). - POST: Create an individual user linked to | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/agents/my-users/<int:user_id>/` | IsAgentRole | Agent functionalities 5, 6, & 8: - GET: View individual user details. - PATCH / PUT: Update permitted user details (name, phone, city, state, date_of_birth, bio | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/notifications/` | IsAuthenticated | Notification List endpoint (`/api/agents/notifications/`). | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agents/notifications/<int:notification_id>/read/` | IsAuthenticated | Notification Mark Read endpoint (`/api/agents/notifications/<int:notification_id>/read/`). | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/notifications/unread-count/` | IsAuthenticated | Notification Unread Count endpoint (`/api/agents/notifications/unread-count/`). | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/password-requests/` | IsAuthenticated, IsAgentRole | Allows an authenticated Agent to view downline password reset requests. Supports ?status=pending (or other statuses) and pagin | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/password-requests/<int:request_id>/reject/` | IsAuthenticated, IsAgentRole | Allows an agent to reject a downline password reset request. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/password-requests/<int:request_id>/reset/` | IsAuthenticated, IsAgentRole | The agent opens a request and clicks "Generate new password". The system generates a new temporary password, retur | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/profile/` | IsAgentRole | Agent functionality 2: View own profile, commission percentage, earnings, and downline user count. Protected: Accessible ONLY by authenticated Agents. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/seamless-token/` | IsAuthenticated, IsAgentRole | Issues a fresh token for the authenticated agent only (never anonymously). | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/support-requests/` | AllowAny | Lists support requests submitted by users managed by the Agent. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agents/support-requests/<str:ticket_id>/status/` | AllowAny | Updates the status (open, in_progress, resolved, closed) and optional note. | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET` | `/api/agents/user-coin-requests/` | AllowAny | Unified endpoint for Agent Portal to view all incoming user coin requests: - BUY requests (CoinPurchaseRequest: player buying coins from agent) - SELL requests | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/user-coin-requests/<str:request_id>/approve/` | IsAgentRole | Approves a player's buy/sell request through the guarded wallet services. Wallet mutations are never performed in the view: the services hold row locks, enforce | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/user-coin-requests/<str:request_id>/reject/` | IsAgentRole | Agent declines a player coin request (Buy or Sell): - BUY: Request rejected, no coins transferred. - SELL: Reserved coins released back to user available balanc | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET`, `POST` | `/api/agents/users/` | IsAgentRole | Agent functionalities 1, 2, 3, 4, & 8: - GET: View all users belonging to this agent (Search by name, phone, email). - POST: Create an individual user linked to | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `GET`, `PUT`, `PATCH`, `DELETE` | `/api/agents/users/<int:user_id>/` | IsAgentRole | Agent functionalities 5, 6, & 8: - GET: View individual user details. - PATCH / PUT: Update permitted user details (name, phone, city, state, date_of_birth, bio | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/users/<int:user_id>/change-password/` | IsAgentRole | Agent directly changes password for one of their downline players: POST /api/agent/users/<user_id>/change-password/ | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/users/<int:user_id>/send-coins/` | IsAgentRole | Agent directly transfers coins to a downline player. Atomically debits the agent's wallet and credits the player's wallet. Both balances are updated and an audi | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agents/users/<int:user_id>/status/` | IsAgentRole | Agent functionality 7 & 8: Activate or deactivate users according to admin policy. Checks agent_profile.can_manage_user_status before applying status change. Pr | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST`, `PATCH` | `/api/agents/users/<int:user_id>/toggle-status/` | IsAgentRole | Agent functionality 7 & 8: Activate or deactivate users according to admin policy. Checks agent_profile.can_manage_user_status before applying status change. Pr | Agent Portal API (`agentgaming`) / Agent compatibility alias |
| `POST` | `/api/agents/users/bulk-create/` | IsAgentRole | Agent functionality 1 (Bulk): An agent can create multiple users in a single request. Protected: Accessible ONLY by authenticated Agents. | Agent Portal API (`agentgaming`) / Agent compatibility alias |

## 04. Wallets, Coin Purchase/Selling & Transactions

- **Why we use this group**: Auditable double-entry wallet balances (`available_coins` + `locked_coins`), coin buy/sell requests, admin/agent coin adjustments, and transaction ledger history.
- **Where used overall**: Syncs real coin balances across **User Portal**, **Agent Portal**, and game engines on every bet, win, deposit, or withdrawal.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/transactions/history/` | IsAuthenticated | List transactions for the authenticated user. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallet/balance/` | IsAuthenticated | Rummy Wallet Balance endpoint (`/api/wallet/balance/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallet/history/` | IsAuthenticated | Rummy Wallet History endpoint (`/api/wallet/history/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallets/balance/` | AllowAny | 2. Get wallet balance API: Retrieves the user's coin wallet breakdown. | **User Portal (usergaming)**: `usergaming\src\App.tsx`, `usergaming\src\pages\UserPanelPage\CoinsTab.tsx` |
| `POST` | `/api/wallets/credit/` | IsAgentOrAdmin | 3. Credit coins API: Adds coins to available_coins and records an auditable CREDIT ledger entry. Admin can credit any user. Agent can credit downline players. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/debit/` | IsAuthenticated | 4. Debit coins API: 7. Validates insufficient balance. 8. Prevents negative balances. Deducts coins from available_coins and records an auditable DEBIT ledger e | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/wallets/deposit-request/` | AllowAny | Business flow 1, 2, 3, 5: - POST: Player submits a coin purchase request to their assigned agent. - GET: List coin purchase requests: - Player: views their own | **User Portal (usergaming)**: `usergaming\src\pages\UserPanelPage\CoinTransactionForm.tsx` |
| `GET`, `POST` | `/api/wallets/deposit-requests/` | AllowAny | Business flow 1, 2, 3, 5: - POST: Player submits a coin purchase request to their assigned agent. - GET: List coin purchase requests: - Player: views their own | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/lock/` | IsAuthenticated | 5. Lock coins API: Moves coins from available_coins to locked_coins (e.g. entering game room or withdrawal hold). 7. Validates insufficient balance. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallets/me/` | AllowAny | 2. Get wallet balance API: Retrieves the user's coin wallet breakdown. | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/wallets/purchase-requests/` | AllowAny | Business flow 1, 2, 3, 5: - POST: Player submits a coin purchase request to their assigned agent. - GET: List coin purchase requests: - Player: views their own | **User Portal (usergaming)**: `usergaming\src\components\Header\WalletModal.tsx` |
| `GET` | `/api/wallets/purchase-requests/<int:request_id>/` | IsAuthenticated | View individual coin purchase request details with payment metadata and audit trail. - Player: can view their own request. - Agent: can view requests from their | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/purchase-requests/<int:request_id>/approve/` | IsAgentOrAdmin | Business flow 6, 7, 8, 10: Agent manually verifies payment and approves the request: - Row-level locking on request entity. - Duplicate approval strictly preven | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/purchase-requests/<int:request_id>/cancel/` | IsAuthenticated | Player cancels their own pending coin purchase request. No coins are reserved for a purchase request, so only the request state changes. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/purchase-requests/<int:request_id>/reject/` | IsAgentOrAdmin | Business flow 6, 7, 9: Agent manually verifies payment and rejects request: - Status set to REJECTED. - Rejection reason stored in agent_remarks. - No coins ded | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallets/purchase-requests/<str:request_id>/` | IsAuthenticated | View individual coin purchase request details with payment metadata and audit trail. - Player: can view their own request. - Agent: can view requests from their | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/purchase-requests/<str:request_id>/approve/` | IsAgentOrAdmin | Business flow 6, 7, 8, 10: Agent manually verifies payment and approves the request: - Row-level locking on request entity. - Duplicate approval strictly preven | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/purchase-requests/<str:request_id>/cancel/` | IsAuthenticated | Player cancels their own pending coin purchase request. No coins are reserved for a purchase request, so only the request state changes. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/purchase-requests/<str:request_id>/reject/` | IsAgentOrAdmin | Business flow 6, 7, 9: Agent manually verifies payment and rejects request: - Status set to REJECTED. - Rejection reason stored in agent_remarks. - No coins ded | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/wallets/selling-requests/` | AllowAny | Business flow 1, 2, 3, 5: - GET: List coin selling requests (Player sees own, Agent sees downline, Admin sees all). Supports filtering by ?status= and ?search=. | **User Portal (usergaming)**: `usergaming\src\components\Header\WalletModal.tsx` |
| `GET` | `/api/wallets/selling-requests/<int:request_id>/` | IsAuthenticated | View details of an individual coin selling request: - Player: can view their own requests. - Agent: can view requests submitted by their assigned downline users | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<int:request_id>/approve/` | IsAgentOrAdmin | Business flow 6 & 7: Agent approves coin selling request: - Reserved coins are transferred from player's locked balance to agent's wallet. - If payment_referenc | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<int:request_id>/cancel/` | IsAuthenticated | Player cancels their pending selling request: - Reserved coins are released back to available balance. - Status set to CANCELLED. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<int:request_id>/confirm-payment/` | IsAgentOrAdmin | Business flow 8: Agent records external payment reference and confirms payment: - Transitions status from APPROVED or PAYMENT_PENDING to PAYMENT_COMPLETED. - St | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<int:request_id>/reject/` | IsAgentOrAdmin | Business flow 6 & 10: Agent rejects selling request: - Reserved coins are released back to user's available balance. - Status set to REJECTED. - Reason stored i | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallets/selling-requests/<str:request_id>/` | IsAuthenticated | View details of an individual coin selling request: - Player: can view their own requests. - Agent: can view requests submitted by their assigned downline users | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<str:request_id>/approve/` | IsAgentOrAdmin | Business flow 6 & 7: Agent approves coin selling request: - Reserved coins are transferred from player's locked balance to agent's wallet. - If payment_referenc | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<str:request_id>/cancel/` | IsAuthenticated | Player cancels their pending selling request: - Reserved coins are released back to available balance. - Status set to CANCELLED. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<str:request_id>/confirm-payment/` | IsAgentOrAdmin | Business flow 8: Agent records external payment reference and confirms payment: - Transitions status from APPROVED or PAYMENT_PENDING to PAYMENT_COMPLETED. - St | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/selling-requests/<str:request_id>/reject/` | IsAgentOrAdmin | Business flow 6 & 10: Agent rejects selling request: - Reserved coins are released back to user's available balance. - Status set to REJECTED. - Reason stored i | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallets/transactions/` | IsAuthenticated | 9. Maintain complete wallet transaction history API: Returns paginated, immutable audit ledger history for the authenticated user. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/transfer/` | IsAuthenticated | Transfers available coins from authenticated sender to a receiver. Deadlock-safe with select_for_update(). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/wallets/unlock/` | IsAuthenticated | 6. Unlock coins API: Moves coins from locked_coins back to available_coins (e.g. game refund or cancellation). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/wallets/users/<int:user_id>/balance/` | IsAgentOrAdmin | Admin or Managing Agent views a specific user's wallet balance. Agent is restricted strictly to players registered under their agency. | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/wallets/withdraw-request/` | AllowAny | Business flow 1, 2, 3, 5: - GET: List coin selling requests (Player sees own, Agent sees downline, Admin sees all). Supports filtering by ?status= and ?search=. | **User Portal (usergaming)**: `usergaming\src\pages\UserPanelPage\CoinTransactionForm.tsx` |
| `GET`, `POST` | `/api/wallets/withdraw-requests/` | AllowAny | Business flow 1, 2, 3, 5: - GET: List coin selling requests (Player sees own, Agent sees downline, Admin sees all). Supports filtering by ?status= and ?search=. | User Portal / Backend API (REST / test suite) |

## 05. In-App Notifications

- **Why we use this group**: Real-time persisted alerts for coin requests, support tickets, agent actions, and result events.
- **Where used overall**: Feeds notification bells and unread badges in **Admin Portal** (`adminNotificationService.ts`) and **Agent Portal** (`notificationService.ts`), paired with WebSockets.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/admin/notifications/` | IsAuthenticated | Notification List endpoint (`/api/admin/notifications/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminNotificationService.ts` |
| `DELETE` | `/api/admin/notifications/<int:notification_id>/` | IsAuthenticated | Notification Delete endpoint (`/api/admin/notifications/<int:notification_id>/`). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PATCH` | `/api/admin/notifications/<int:notification_id>/read/` | IsAuthenticated | Notification Mark Read endpoint (`/api/admin/notifications/<int:notification_id>/read/`). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/admin/notifications/mark-all-read/` | IsAuthenticated | Notification Mark All Read endpoint (`/api/admin/notifications/mark-all-read/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminNotificationService.ts` |
| `GET` | `/api/admin/notifications/unread-count/` | IsAuthenticated | Notification Unread Count endpoint (`/api/admin/notifications/unread-count/`). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/notifications/` | IsAuthenticated | Notification List endpoint (`/api/notifications/`). | User Portal / Backend API (REST / test suite) |
| `DELETE` | `/api/notifications/<int:notification_id>/` | IsAuthenticated | Notification Delete endpoint (`/api/notifications/<int:notification_id>/`). | User Portal / Backend API (REST / test suite) |
| `POST`, `PATCH` | `/api/notifications/<int:notification_id>/mark-read/` | IsAuthenticated | Notification Mark Read endpoint (`/api/notifications/<int:notification_id>/mark-read/`). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/notifications/mark-all-read/` | IsAuthenticated | Notification Mark All Read endpoint (`/api/notifications/mark-all-read/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/notifications/unread-count/` | IsAuthenticated | Notification Unread Count endpoint (`/api/notifications/unread-count/`). | User Portal / Backend API (REST / test suite) |

## 06. Casino Catalog, Casino Manager & Live Engine Controls

- **Why we use this group**: Game registry (`Dragon Tiger`, `Andar Bahar`, `Lucky 7`, `Teen Patti`, `Matka`), coin limits, enable/disable toggles, live spot-bet aggregation, synchronized 20s/15s timers, and manual/automatic result declaration + analytics.
- **Where used overall**: Connects **Admin Portal → Casino** (`admingaming`), **Casino Manager Portal** (`casino-manager` Game List & Live Game Settings), and **User Portal** table limits/results.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/admin/casino/analytics/` | IsAdminOrManagerRole | Aggregates real per-game analytics (revenueCoins, betsCount, playerPayoutCoins, winRate, chartData) across | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/admin/casino/live-state/` | IsAdminOrManagerRole | Authoritative live sync state for Casino Manager. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/admin/casino/rooms/` | IsAdminOrManagerRole | List every individual room across all 5 games. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/admin/casino/rooms/<str:game_type>/<str:room_id>/` | IsAdminOrManagerRole | Detailed room monitor: participating users, individual bets, total bet, rounds, winners/losers, settlement st | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/admin/casino/rooms/<str:game_type>/<str:room_id>/declare/` | IsAdminOrManagerRole | Admin declares result for a room/round. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/admin/casino/rounds/` | IsAdminOrManagerRole | Active & completed rounds across all 5 games. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/admin/casino/transactions/` | IsAdminOrManagerRole | Admin view of wallet transactions & game history. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/admin/live-rounds/` | IsAdminOrManagerRole | Admin Live Round List endpoint (`/api/admin/live-rounds/`). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/admin/live-rounds/declare/` | IsAdminOrManagerRole | Admin Live Round Declare endpoint (`/api/admin/live-rounds/declare/`). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/casino-manager/games/` | IsAdminOrManagerRole | Returns all games along with Admin-created rooms, coin limits, and active/inactive status. | **Casino Manager Portal (casino-manager)**: `casino-manager\src\services\casinoManagerService.ts` |
| `POST`, `PUT`, `PATCH` | `/api/casino-manager/games/<str:game_id_or_slug>/limits/` | IsAdminOrManagerRole | Allows Casino Manager to set min/max coin limits on a game and propagates to rooms & User Pan | Casino Manager Portal API (`casino-manager`) |
| `POST`, `PATCH` | `/api/casino-manager/games/<str:game_id_or_slug>/toggle-status/` | IsAdminOrManagerRole | Allows Casino Manager to enable or disable a game (reflected immediately in User Panel). | Casino Manager Portal API (`casino-manager`) |
| `GET` | `/api/casino-manager/live-engines/` | IsAdminOrManagerRole | Returns real-time server-synced Game Settings engines (Dragon Tiger, Andar Bahar, Lucky 7, Teen Patti, Rummy) with 2s star | **Casino Manager Portal (casino-manager)**: `casino-manager\src\services\casinoManagerService.ts` |
| `POST` | `/api/casino-manager/live-engines/<str:game_slug>/declare/` | IsAdminOrManagerRole | Manager declares winning side during the 15-second declaration window (2s after start). | Casino Manager Portal API (`casino-manager`) |
| `POST` | `/api/casino-manager/login/` | AllowAny | Casino Manager Login (POST /api/casino-manager/login/) Authenticates Managers (role=MANAGER) or Admins (role=ADMIN) using email, mobile, or username. | **Casino Manager Portal (casino-manager)**: `casino-manager\src\context\AuthContext.tsx` |
| `GET` | `/api/casino-manager/rooms/` | IsAdminOrManagerRole | Lists all Admin-created GameRooms for the Casino Manager portal. | **Casino Manager Portal (casino-manager)**: `casino-manager\src\services\casinoManagerService.ts` |
| `GET` | `/api/games/` | AllowAny | Public game catalog endpoint. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/games/<str:game_id_or_slug>/` | AllowAny | Public game details view. | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/games/admin/` | IsAdminOrManagerRole | Admin Game List Create endpoint (`/api/games/admin/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET`, `PUT`, `PATCH` | `/api/games/admin/<str:game_id_or_slug>/` | IsAdminOrManagerRole | Admin Game Detail endpoint (`/api/games/admin/<str:game_id_or_slug>/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST` | `/api/games/admin/<str:game_id_or_slug>/toggle-status/` | IsAdminOrManagerRole | Admin Game Toggle Status endpoint (`/api/games/admin/<str:game_id_or_slug>/toggle-status/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/games/admin/banners/` | IsAdminRole | Admin Banner List Create endpoint (`/api/games/admin/banners/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/games/admin/banners/<str:slot_id>/` | IsAdminRole | Admin Banner Detail endpoint (`/api/games/admin/banners/<str:slot_id>/`). | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET` | `/api/games/banners/hero/` | AllowAny | Public Hero Banners endpoint (`/api/games/banners/hero/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/games/public/` | AllowAny | Public game catalog endpoint. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/games/public/<str:game_id_or_slug>/` | AllowAny | Public game details view. | User Portal / Backend API (REST / test suite) |

## 07. Game Rooms, Matchmaking & CMS Banners

- **Why we use this group**: Admin-created game rooms & match tables (syncing across Admin, Casino Manager, and User panels), player join/leave/start coin locking, and CMS hero slider banner slots.
- **Where used overall**: Powers **Admin Portal → Create Match & CMS Banners**, **Casino Manager → Game List**, and **User Portal → Home Hero Slider & Lobbies**.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET`, `POST` | `/api/admin/banners/` | AllowAny | Admin endpoints for managing platform hero slider banners (CMS Banners). GET /api/admin/banners/ -> list banner slots POST /api/admin/banners/ -> add new banner | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST`, `PUT`, `DELETE` | `/api/admin/banners/<str:slot_id>/` | AllowAny | Admin endpoints for updating and removing banner slots. PUT /api/admin/banners/<slot_id>/ -> update slot POST /api/admin/banners/<slot_id>/ -> update slot alias | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET`, `POST` | `/api/admin/rooms/` | AllowAny | Admin endpoints for managing and creating platform match rooms. GET /api/rooms/admin/matches/ -> list match rooms POST /api/rooms/admin/matches/ -> create match | **Admin Portal (admingaming)**: `admingaming\src\services\mock\matchService.ts` |
| `POST`, `DELETE` | `/api/admin/rooms/<str:room_id>/` | AllowAny | Admin action endpoints for room simulate-join, reset, and delete. POST /api/rooms/admin/matches/<room_id>/simulate-join/ POST /api/rooms/admin/matches/<room_id> | **Admin Portal (admingaming)**: `admingaming\src\services\mock\matchService.ts` |
| `POST`, `DELETE` | `/api/admin/rooms/<str:room_id>/reset-joined/` | AllowAny | Admin action endpoints for room simulate-join, reset, and delete. POST /api/rooms/admin/matches/<room_id>/simulate-join/ POST /api/rooms/admin/matches/<room_id> | **Admin Portal (admingaming)**: `admingaming\src\services\mock\matchService.ts` |
| `POST`, `DELETE` | `/api/admin/rooms/<str:room_id>/simulate-join/` | AllowAny | Admin action endpoints for room simulate-join, reset, and delete. POST /api/rooms/admin/matches/<room_id>/simulate-join/ POST /api/rooms/admin/matches/<room_id> | **Admin Portal (admingaming)**: `admingaming\src\services\mock\matchService.ts` |
| `GET`, `POST` | `/api/banners/admin/` | AllowAny | Admin endpoints for managing platform hero slider banners (CMS Banners). GET /api/admin/banners/ -> list banner slots POST /api/admin/banners/ -> add new banner | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PUT`, `DELETE` | `/api/banners/admin/<str:slot_id>/` | AllowAny | Admin endpoints for updating and removing banner slots. PUT /api/admin/banners/<slot_id>/ -> update slot POST /api/admin/banners/<slot_id>/ -> update slot alias | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/banners/hero/` | AllowAny | Public endpoint providing hero section banners for the user portal. GET /api/rooms/hero-banners/ | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/rooms/` | IsAuthenticated | GET: List active waiting rooms in the public game lobby with filters. POST: Create a new game room, lock host entry stake, and assign Seat 1. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/<str:room_id_or_code>/` | IsAuthenticated | GET: Retrieve complete game room details, table seats, participants, and rules by ID or room code. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/<str:room_id_or_code>/cancel/` | IsAuthenticated | POST: Cancel a WAITING room. Allowed only for the room host or platform administrators. Refunds all active players their locked entry stakes. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/<str:room_id_or_code>/join/` | IsAuthenticated | POST: Join an active WAITING game room. Verifies user coin balance, locks table stake, and assigns the next open seat. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/<str:room_id_or_code>/leave/` | IsAuthenticated | POST: Leave a WAITING room. Refunds user's locked entry stake and frees their seat. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/<str:room_id_or_code>/ready/` | IsAuthenticated | POST: Toggle player readiness flag within a WAITING room. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/<str:room_id_or_code>/start/` | IsAuthenticated | POST: Start the match in a WAITING room. Allowed only for the room host or platform administrators. Verifies minimum player count, transitions room to IN_PROGRE | User Portal / Backend API (REST / test suite) |
| `GET`, `POST` | `/api/rooms/admin/` | IsAdminOrManagerRole | 1. Admin creates multiple rooms for each game. View all rooms with pagination and filters (accessible to Admin and Casino Manager). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `PUT`, `PATCH` | `/api/rooms/admin/<str:room_id_or_code>/` | IsAdminOrManagerRole | Select room and update configurations. 9. Update room configurations (accessible to Admin and Casino Manager). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/rooms/admin/<str:room_id_or_code>/players/` | IsAdminRole | 10. View players currently in rooms. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/rooms/admin/<str:room_id_or_code>/players/<int:player_id>/remove/` | IsAdminRole | Remove a player or bot from a room seat. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST` | `/api/rooms/admin/<str:room_id_or_code>/toggle-status/` | IsAdminOrManagerRole | 8. Activate or deactivate rooms (accessible to Admin and Casino Manager). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/rooms/admin/banners/` | AllowAny | Admin endpoints for managing platform hero slider banners (CMS Banners). GET /api/admin/banners/ -> list banner slots POST /api/admin/banners/ -> add new banner | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `PUT`, `DELETE` | `/api/rooms/admin/banners/<str:slot_id>/` | AllowAny | Admin endpoints for updating and removing banner slots. PUT /api/admin/banners/<slot_id>/ -> update slot POST /api/admin/banners/<slot_id>/ -> update slot alias | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/rooms/admin/matches/` | AllowAny | Admin endpoints for managing and creating platform match rooms. GET /api/rooms/admin/matches/ -> list match rooms POST /api/rooms/admin/matches/ -> create match | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `DELETE` | `/api/rooms/admin/matches/<str:room_id>/` | AllowAny | Admin action endpoints for room simulate-join, reset, and delete. POST /api/rooms/admin/matches/<room_id>/simulate-join/ POST /api/rooms/admin/matches/<room_id> | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `DELETE` | `/api/rooms/admin/matches/<str:room_id>/reset-joined/` | AllowAny | Admin action endpoints for room simulate-join, reset, and delete. POST /api/rooms/admin/matches/<room_id>/simulate-join/ POST /api/rooms/admin/matches/<room_id> | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `POST`, `DELETE` | `/api/rooms/admin/matches/<str:room_id>/simulate-join/` | AllowAny | Admin action endpoints for room simulate-join, reset, and delete. POST /api/rooms/admin/matches/<room_id>/simulate-join/ POST /api/rooms/admin/matches/<room_id> | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/rooms/create/` | IsAuthenticated | GET: List active waiting rooms in the public game lobby with filters. POST: Create a new game room, lock host entry stake, and assign Seat 1. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/hero-banners/` | AllowAny | Public endpoint providing hero section banners for the user portal. GET /api/rooms/hero-banners/ | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/hero/` | AllowAny | Public endpoint providing hero section banners for the user portal. GET /api/rooms/hero-banners/ | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/scheduled/` | AllowAny | Lists Admin-created scheduled rooms for the User Panel with live open-time status. | **User Portal (usergaming)**: `usergaming\src\components\ImageSlider\ImageSlider.tsx` |
| `GET` | `/api/rooms/scheduled/<str:room_id>/open/` | AllowAny | Checks whether the current server time matches/exceeds the Admin's scheduled time. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/tables/` | IsAuthenticated | Public listing of active platform GameRooms for player lobby. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/tables/<str:room_id_or_code>/` | IsAuthenticated | Public details of an active GameRoom. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/user/active/` | IsAuthenticated | Returns currently seated room and seat details if user is in an active/waiting room. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/user/games/` | IsAuthenticated | 1. User views available games. GET /api/rooms/user/games/ Returns all active games available to play along with open room counts. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/user/games/<str:game_id_or_slug>/rooms/` | IsAuthenticated | 2 & 3. User selects a game -> Backend returns available rooms. GET /api/rooms/user/games/<game_id_or_slug>/rooms/ Returns open waiting tables for the chosen gam | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/user/history/` | IsAuthenticated | Maintain complete room history. GET /api/rooms/user/history/ Returns all historical room participations for the logged-in user. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rooms/user/rooms/<str:room_id_or_code>/` | IsAuthenticated | 4. User selects a room. GET /api/rooms/user/rooms/<room_id_or_code>/ Returns complete room details, capacity, stake boundaries, and seated players. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/user/rooms/<str:room_id_or_code>/join/` | IsAuthenticated | 5-9. User enters coins to play & backend joins room. POST /api/rooms/user/rooms/<room_id_or_code>/join/ Payload: {"entry_coins": "100.00"} Validates balance, ch | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/user/rooms/<str:room_id_or_code>/leave/` | IsAuthenticated | 10 & 11. User leaves before game starts -> locked coins released. POST /api/rooms/user/rooms/<room_id_or_code>/leave/ Releases eligible locked coins back to use | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rooms/user/rooms/<str:room_id_or_code>/start/` | IsAuthenticated | 12. When the game starts, participation becomes active. POST /api/rooms/user/rooms/<room_id_or_code>/start/ Transitions room match status to PLAYING and seated | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/v1/matches/admin/rooms/` | IsAdminRole | Admin Match Room List Create endpoint (`/api/v1/matches/admin/rooms/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/matches/admin/rooms/<str:room_id>/` | IsAdminRole | Admin Match Room Action endpoint (`/api/v1/matches/admin/rooms/<str:room_id>/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/matches/admin/rooms/<str:room_id>/reset-joined/` | IsAdminRole | Admin Match Room Action endpoint (`/api/v1/matches/admin/rooms/<str:room_id>/reset-joined/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/matches/admin/rooms/<str:room_id>/simulate-join/` | IsAdminRole | Admin Match Room Action endpoint (`/api/v1/matches/admin/rooms/<str:room_id>/simulate-join/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/matches/rooms/` | AllowAny | Lists playable rooms for a game. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/matches/rooms/<str:room_id_or_code>/` | AllowAny | Retrieves specific room details and seated players. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |

## 08. Satta Matka

- **Why we use this group**: Full Satta Matka backend: 10 markets (including the 7 weekday featured markets), live server-redacted Open/Close/Full status, 7-day result charts, 11 game types/rates, atomic bet placement, admin result declaration with auto-settlement, holidays, and settlement rollbacks.
- **Where used overall**: Powers **User Portal → Home Featured Market & Matka Page** (`LiveMarket.tsx`, `ResultPanelChart.tsx`, `matkaBackendService.ts`, `marketService.ts`) and all 6 **Admin Portal → Matka** pages.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/matka/admin/bets/` | IsAdminOrManagerRole | Admin/Manager monitors Matka bets across markets and players. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST` | `/api/matka/admin/declare-result/` | IsAdminOrManagerRole | Admin/Manager declares Open / Close / Full Matka result, auto-derives Ank & Jodi, credits winners, and records settlement. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `GET`, `POST` | `/api/matka/admin/holidays/` | IsAdminOrManagerRole | Admin/Manager lists or creates Matka market holiday entries. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `DELETE` | `/api/matka/admin/holidays/<str:holiday_id>/` | IsAdminOrManagerRole | Admin/Manager deletes a Matka holiday entry. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET`, `POST` | `/api/matka/admin/markets/` | IsAdminOrManagerRole | Admin/Manager lists all Matka markets with live bet stats, or creates a new Matka bazaar. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST`, `PATCH` | `/api/matka/admin/markets/<str:market_id>/status/` | IsAdminOrManagerRole | Admin/Manager toggles live Matka market status (live_open / result_awaited / suspended / closed). | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/matka/admin/rates/` | IsAdminOrManagerRole | Admin/Manager views payout ratios and min/max stake bounds for all 11 Matka game types. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST`, `PATCH` | `/api/matka/admin/rates/<str:game_type_id>/` | IsAdminOrManagerRole | Admin/Manager updates payout ratio or min/max bet bounds for a Matka game type. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/matka/admin/settlements/` | IsAdminOrManagerRole | Admin/Manager views Matka settlement batch summaries and total credited payouts. | **Admin Portal (admingaming)**: `admingaming\src\services\adminService.ts` |
| `POST` | `/api/matka/admin/settlements/<str:settlement_id>/void/` | IsAdminOrManagerRole | Admin/Manager marks a Matka settlement batch as rolled back. | Backend Admin API (Admin Portal / Django Admin / API tests) |
| `GET` | `/api/matka/bets/` | IsAuthenticated | Lists authenticated player Matka bets and settlement statuses. | **User Portal (usergaming)**: `usergaming\src\services\matka\matkaBackendService.ts` |
| `GET` | `/api/matka/configs/` | AllowAny | Returns all 11 Matka game types, payout multipliers, min/max bet bounds, and enabled flags. | **User Portal (usergaming)**: `usergaming\src\services\matka\matkaBackendService.ts` |
| `GET` | `/api/matka/featured/` | AllowAny | Returns today's weekday-featured Matka market, live timer/countdown, server-redacted today result, and 7-day history. | **User Portal (usergaming)**: `usergaming\src\services\marketService.ts` |
| `GET` | `/api/matka/markets/` | AllowAny | Lists all active Satta Matka markets, schedules, live status, and current/last result. | **User Portal (usergaming)**: `usergaming\src\services\matka\matkaBackendService.ts` |
| `GET` | `/api/matka/markets/<str:market_id>/history/` | AllowAny | Returns newest-first historical declared results (Open, Jodi, Close) for the 7-day result chart. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/matka/markets/<str:market_id>/today-result/` | AllowAny | Returns today's server-redacted result (BEFORE_OPEN / OPEN_REVEALED / CLOSED) for a Matka market. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/matka/place-bet/` | IsAuthenticated | Places a Matka bet with idempotency protection and atomic wallet debit. | **User Portal (usergaming)**: `usergaming\src\services\matka\matkaBackendService.ts` |
| `GET` | `/api/matka/results/` | AllowAny | Lists declared Matka results across markets (filterable by market_id). | **User Portal (usergaming)**: `usergaming\src\services\matka\matkaBackendService.ts` |

## 09. Dragon Tiger Casino

- **Why we use this group**: Synchronized Dragon Tiger casino rounds: 20s Deal Now round sync, Dragon/Tiger/Tie bet placement, dealing/settlement, and room state polling.
- **Where used overall**: Powers **User Portal → Dragon Tiger** (`dragonTigerService.ts`, `useDragonTiger.ts`) and **Admin/Manager** live round monitoring.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/dragon-tiger/confirm-bet/` | IsAuthenticated | Atomically debits wallet and places the live bet. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `POST` | `/api/v1/dragon-tiger/deal-now/` | IsAuthenticated | Triggers the authoritative 2-second Deal Now countdown followed by the 18-second game timer. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `POST` | `/api/v1/dragon-tiger/deal/` | IsAuthenticated | Triggers card deal, round settlement, payout calculation, and wallet credit. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `POST` | `/api/v1/dragon-tiger/enter-room/` | IsAuthenticated | User enters room; returns current betting window, room parameters, and active round. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `GET` | `/api/v1/dragon-tiger/history/` | IsAuthenticated | Retrieves user's bet history across Dragon Tiger rounds. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `GET` | `/api/v1/dragon-tiger/leaderboard/` | IsAuthenticated | Retrieves top winning players in Dragon Tiger. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `POST` | `/api/v1/dragon-tiger/leave-room/` | IsAuthenticated | Leaves the specified Dragon Tiger room. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `POST` | `/api/v1/dragon-tiger/place-bet/` | IsAuthenticated | Validates bet parameters and returns confirmation preview. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `GET` | `/api/v1/dragon-tiger/result/<int:round_id>/` | IsAuthenticated | Fetches round outcome, dealt cards, and player bets for the specified round. | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `GET` | `/api/v1/dragon-tiger/rooms/` | IsAuthenticated | Lists active Dragon Tiger rooms (creating a default room if none exist). | **User Portal (usergaming)**: `usergaming\src\services\dragonTigerService.ts` |
| `GET` | `/api/v1/dragon-tiger/state/` | IsAuthenticated | Returns the authoritative round snapshot for reconnection / page refresh recovery. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |

## 10. Lucky 7

- **Why we use this group**: Dice/Card prediction rounds (Below 7 / Exact 7 / Above 7) with 20s synchronized round cycle, atomic betting, dealing/settlement, and history.
- **Where used overall**: Powers **User Portal → Lucky 7** (`lucky7Service.ts`, `useLucky7.ts`).

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET`, `POST` | `/api/lucky7/<str:bet_id>/result/` | IsAuthenticated | GET is kept as a backwards-compatible alias for existing clients/tests; both paths apply the s | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/lucky7/history/` | IsAuthenticated | Returns user's Lucky 7 betting history. | **User Portal (usergaming)**: `usergaming\src\services\lucky7Service.ts` |
| `POST` | `/api/lucky7/place-bet/` | IsAuthenticated | Places a Lucky 7 bet and debits wallet. | **User Portal (usergaming)**: `usergaming\src\services\lucky7Service.ts` |
| `GET` | `/api/lucky7/rooms/` | IsAuthenticated | Returns Lucky 7 table configuration. | User Portal / Backend API (REST / test suite) |

## 11. Andar Bahar

- **Why we use this group**: Card dealing rounds (Andar / Bahar) with room listing, atomic betting, 20s round deal/settle, and bet history.
- **Where used overall**: Powers **User Portal → Andar Bahar** (`andhraBharService.ts`).

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/game/<str:game_id>/` | IsAuthenticated | Fetches remaining countdown time and game status. | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `POST` | `/api/game/create/` | IsAuthenticated | Creates a new game round, deducts bet amount from wallet, starts timer. | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/game/history/` | IsAuthenticated | Retrieves user's previous Andhra Bhar rounds. | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/game/rooms/` | IsAuthenticated | Returns active Andar Bahar table configuration and active round count. | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |

## 12. Teen Patti

- **Why we use this group**: Enterprise multi-player Teen Patti tables: room/round lifecycle, ante/boot, blind/seen play, chaal/raise/pack, sideshow, show, settlements, and audit logs.
- **Where used overall**: Powers **User Portal → Teen Patti** (`teenPattiService.ts` / `public/teenpatti.bundle.js`).

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/teenpatti/call/` | IsAuthenticated | Call endpoint (`/api/teenpatti/call/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/deal/` | IsAuthenticated | Deal endpoint (`/api/teenpatti/deal/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `GET` | `/api/teenpatti/game-state/` | IsAuthenticated | Game State endpoint (`/api/teenpatti/game-state/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `GET` | `/api/teenpatti/history/` | IsAuthenticated | Player's Teen Patti settlement history. | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/join-room/` | IsAuthenticated | Join Room endpoint (`/api/teenpatti/join-room/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/leave-room/` | IsAuthenticated | Leaves a waiting room. | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/pack/` | IsAuthenticated | Pack endpoint (`/api/teenpatti/pack/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/place-bet/` | IsAuthenticated | Place Bet endpoint (`/api/teenpatti/place-bet/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/raise/` | IsAuthenticated | Raise endpoint (`/api/teenpatti/raise/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `GET` | `/api/teenpatti/result/` | IsAuthenticated | Game Result endpoint (`/api/teenpatti/result/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `GET` | `/api/teenpatti/rooms/` | IsAuthenticated | Lists active Teen Patti rooms. | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/see-cards/` | IsAuthenticated | See Cards endpoint (`/api/teenpatti/see-cards/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/settle-table/` | IsAuthenticated | Settle Table endpoint (`/api/teenpatti/settle-table/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/show/` | IsAuthenticated | Show endpoint (`/api/teenpatti/show/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |
| `POST` | `/api/teenpatti/side-show/` | IsAuthenticated | Side Show endpoint (`/api/teenpatti/side-show/`). | **User Portal (usergaming)**: `usergaming\src\services\teenPattiService.ts` |

## 13. Rummy

- **Why we use this group**: Real-money 13-card Rummy rooms and gameplay: join/start room, draw/discard cards, meld declare/drop, status, results, and Rummy wallet history.
- **Where used overall**: Powers **User Portal → Gin Rummy & Master Rummy** plus WebSocket game sync.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET`, `POST` | `/api/game/<str:game_id>/result/` | IsAuthenticated | GET remains as a backwards-compatible settlement alias for existing clients. Declare | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/game/<str:game_id>/status/` | IsAuthenticated | Fetches remaining countdown time and game status. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game/declare/` | IsAuthenticated | Rummy Declare Game endpoint (`/api/game/declare/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `POST` | `/api/game/discard-card/` | IsAuthenticated | Rummy Discard Card endpoint (`/api/game/discard-card/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `POST` | `/api/game/draw-card/` | IsAuthenticated | Rummy Draw Card endpoint (`/api/game/draw-card/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `POST` | `/api/game/drop/` | IsAuthenticated | Rummy Drop Game endpoint (`/api/game/drop/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/game/result/` | IsAuthenticated | Rummy Game Result endpoint (`/api/game/result/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `POST` | `/api/game/start/` | IsAuthenticated | Rummy Start Game endpoint (`/api/game/start/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/game/status/` | IsAuthenticated | Rummy Game Status endpoint (`/api/game/status/`). | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `POST` | `/api/rooms/join/` | IsAuthenticated | Validate balance, deduct bet, and join Rummy session. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/game/declare/` | IsAuthenticated | Rummy Declare Game endpoint (`/api/rummy/game/declare/`). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/game/discard-card/` | IsAuthenticated | Rummy Discard Card endpoint (`/api/rummy/game/discard-card/`). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/game/draw-card/` | IsAuthenticated | Rummy Draw Card endpoint (`/api/rummy/game/draw-card/`). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/game/drop/` | IsAuthenticated | Rummy Drop Game endpoint (`/api/rummy/game/drop/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rummy/game/result/` | IsAuthenticated | Rummy Game Result endpoint (`/api/rummy/game/result/`). | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/game/start/` | IsAuthenticated | Rummy Start Game endpoint (`/api/rummy/game/start/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rummy/game/status/` | IsAuthenticated | Rummy Game Status endpoint (`/api/rummy/game/status/`). | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/rummy/rooms/` | IsAuthenticated | GET: List available Rummy rooms. | **User Portal (usergaming)**: `usergaming\src\components\CasinoGame\RummyGameArena.tsx` |
| `POST` | `/api/rummy/rooms/join/` | IsAuthenticated | Validate balance, deduct bet, and join Rummy session. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/rooms/leave/` | IsAuthenticated | Leave a WAITING Rummy session and refund entry bet. | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/rummy/table/action/` | IsAuthenticated | Record and validate Rummy table gameplay actions (draw, discard, declare, drop). | **User Portal (usergaming)**: `usergaming\src\components\CasinoGame\RummyGameArena.tsx` |
| `POST` | `/api/rummy/table/buy-in/` | AllowAny | Atomically deduct table buy-in from user's MySQL wallet. | **User Portal (usergaming)**: `usergaming\src\components\CasinoGame\RummyGameArena.tsx` |
| `POST` | `/api/rummy/table/settle-win/` | AllowAny | Idempotently credit Rummy winnings to user's MySQL wallet. | **User Portal (usergaming)**: `usergaming\src\components\CasinoGame\RummyGameArena.tsx` |
| `GET` | `/api/rummy/wallet/balance/` | IsAuthenticated | Rummy Wallet Balance endpoint (`/api/rummy/wallet/balance/`). | **User Portal (usergaming)**: `usergaming\src\components\CasinoGame\RummyGameArena.tsx` |
| `GET` | `/api/rummy/wallet/history/` | IsAuthenticated | Rummy Wallet History endpoint (`/api/rummy/wallet/history/`). | User Portal / Backend API (REST / test suite) |

## 14. Game Sessions & Audit

- **Why we use this group**: Generic multiplayer game session lifecycle: create session, disconnect/reconnect handling, cancellation, completion, settlement execution, and settlement audit records.
- **Where used overall**: Backend core ledger & session tracking (`apps/game_sessions/`) supporting room-based games.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/game-sessions/<str:session_code_or_id>/` | IsAuthenticated | 4 & 5. Inspect session details, participants, pot, timestamps, and outcome. GET /api/game-sessions/<session_code_or_id>/ | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game-sessions/<str:session_code_or_id>/cancel/` | IsAuthenticated | 7. Handle game cancellations & refund all participants. POST /api/game-sessions/<session_code_or_id>/cancel/ Payload: {"reason": "Host left / technical error"} | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game-sessions/<str:session_code_or_id>/complete/` | IsAuthenticated | 9. Validate game completion & settle prize pot. POST /api/game-sessions/<session_code_or_id>/complete/ Payload: {"winner_id": 5, "result_summary": {...}} | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game-sessions/<str:session_code_or_id>/disconnect/` | IsAuthenticated | 6. Handle player disconnections. POST /api/game-sessions/<session_code_or_id>/disconnect/ Payload: {"user_id": 4, "reason": "Network lost"} (user_id optional, d | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game-sessions/<str:session_code_or_id>/reconnect/` | IsAuthenticated | Handle player reconnection. POST /api/game-sessions/<session_code_or_id>/reconnect/ | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game-sessions/<str:session_code_or_id>/settle/` | IsAuthenticated | Trusted game engine settlement endpoint: - Verifies outcome_type (WIN, TIE, CANCELLED) - Validates winner(s | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/game-sessions/<str:session_code_or_id>/settlement/` | IsAuthenticated | Retrieves the complete audit trail and cryptographic payout breakdown for a settled session. | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/game-sessions/active/` | IsAuthenticated | 5. Track session status & list ongoing active sessions. GET /api/game-sessions/active/ | User Portal / Backend API (REST / test suite) |
| `POST` | `/api/game-sessions/create/` | IsAuthenticated | 1. Create game sessions when rooms are ready. POST /api/game-sessions/create/ Payload: {"room": "GR-XXXXXX"} | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/game-sessions/history/` | IsAuthenticated | 8. Maintain game participation history for players. GET /api/game-sessions/history/ | User Portal / Backend API (REST / test suite) |
| `GET` | `/api/game-sessions/room/<str:room_code_or_id>/history/` | IsAuthenticated | 10. Support multiple sessions for the same room over time. GET /api/game-sessions/room/<room_code_or_id>/history/ Lists all sessions sequentially hosted in this | User Portal / Backend API (REST / test suite) |

## 15. Versioned `/api/v1/...` Domain Routes

- **Why we use this group**: Clean REST v1 namespaced mirror (`/api/v1/<domain>/...`) over `users`, `wallet`, `games`, `andhra-bhar`, `lucky-7`, `teenpatti`, `rummy`, and `notifications`.
- **Where used overall**: Standardized v1 API gateway routes mounted in [config/api_v1_urls.py](file:///C:/gaming/backendgaming/config/api_v1_urls.py) for modular access alongside direct portal aliases.

| Method(s) | Endpoint | Auth / Permission | Why We Use It | Where We Use It |
| :--- | :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/andhra-bhar/<str:game_id>/` | IsAuthenticated | Fetches remaining countdown time and game status. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/andhra-bhar/<str:game_id>/result/` | IsAuthenticated | GET remains as a backwards-compatible settlement alias for existing clients. Declare | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/andhra-bhar/<str:game_id>/status/` | IsAuthenticated | Fetches remaining countdown time and game status. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/andhra-bhar/create/` | IsAuthenticated | Creates a new game round, deducts bet amount from wallet, starts timer. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/andhra-bhar/history/` | IsAuthenticated | Retrieves user's previous Andhra Bhar rounds. | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/v1/andhra-bhar/rooms/` | IsAuthenticated | Returns active Andar Bahar table configuration and active round count. | **User Portal (usergaming)**: `usergaming\src\services\andhraBharService.ts` |
| `GET` | `/api/v1/games/` | AllowAny | Public game catalog endpoint. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/games/<str:game_id_or_slug>/` | AllowAny | Public game details view. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/games/admin/` | IsAdminOrManagerRole | Admin Game List Create endpoint (`/api/v1/games/admin/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `PUT`, `PATCH` | `/api/v1/games/admin/<str:game_id_or_slug>/` | IsAdminOrManagerRole | Admin Game Detail endpoint (`/api/v1/games/admin/<str:game_id_or_slug>/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/games/admin/<str:game_id_or_slug>/toggle-status/` | IsAdminOrManagerRole | Admin Game Toggle Status endpoint (`/api/v1/games/admin/<str:game_id_or_slug>/toggle-status/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/games/admin/banners/` | IsAdminRole | Admin Banner List Create endpoint (`/api/v1/games/admin/banners/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/games/admin/banners/<str:slot_id>/` | IsAdminRole | Admin Banner Detail endpoint (`/api/v1/games/admin/banners/<str:slot_id>/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/games/banners/hero/` | AllowAny | Public Hero Banners endpoint (`/api/v1/games/banners/hero/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/games/public/` | AllowAny | Public game catalog endpoint. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/games/public/<str:game_id_or_slug>/` | AllowAny | Public game details view. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/lucky-7/<str:bet_id>/result/` | IsAuthenticated | GET is kept as a backwards-compatible alias for existing clients/tests; both paths apply the s | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/lucky-7/history/` | IsAuthenticated | Returns user's Lucky 7 betting history. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/lucky-7/place-bet/` | IsAuthenticated | Places a Lucky 7 bet and debits wallet. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/lucky-7/rooms/` | IsAuthenticated | Returns Lucky 7 table configuration. | **User Portal (usergaming)**: `usergaming\src\services\lucky7Service.ts` |
| `GET` | `/api/v1/notifications/` | IsAuthenticated | Notification List endpoint (`/api/v1/notifications/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `DELETE` | `/api/v1/notifications/<int:notification_id>/` | IsAuthenticated | Notification Delete endpoint (`/api/v1/notifications/<int:notification_id>/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST`, `PATCH` | `/api/v1/notifications/<int:notification_id>/mark-read/` | IsAuthenticated | Notification Mark Read endpoint (`/api/v1/notifications/<int:notification_id>/mark-read/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/notifications/mark-all-read/` | IsAuthenticated | Notification Mark All Read endpoint (`/api/v1/notifications/mark-all-read/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/notifications/unread-count/` | IsAuthenticated | Notification Unread Count endpoint (`/api/v1/notifications/unread-count/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/game/declare/` | IsAuthenticated | Rummy Declare Game endpoint (`/api/v1/rummy/game/declare/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/game/discard-card/` | IsAuthenticated | Rummy Discard Card endpoint (`/api/v1/rummy/game/discard-card/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/game/draw-card/` | IsAuthenticated | Rummy Draw Card endpoint (`/api/v1/rummy/game/draw-card/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/game/drop/` | IsAuthenticated | Rummy Drop Game endpoint (`/api/v1/rummy/game/drop/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/rummy/game/result/` | IsAuthenticated | Rummy Game Result endpoint (`/api/v1/rummy/game/result/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/game/start/` | IsAuthenticated | Rummy Start Game endpoint (`/api/v1/rummy/game/start/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/rummy/game/status/` | IsAuthenticated | Rummy Game Status endpoint (`/api/v1/rummy/game/status/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/rummy/rooms/` | IsAuthenticated | GET: List available Rummy rooms. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/rooms/join/` | IsAuthenticated | Validate balance, deduct bet, and join Rummy session. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/rooms/leave/` | IsAuthenticated | Leave a WAITING Rummy session and refund entry bet. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/table/action/` | IsAuthenticated | Record and validate Rummy table gameplay actions (draw, discard, declare, drop). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/table/buy-in/` | AllowAny | Atomically deduct table buy-in from user's MySQL wallet. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/rummy/table/settle-win/` | AllowAny | Idempotently credit Rummy winnings to user's MySQL wallet. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/rummy/wallet/balance/` | IsAuthenticated | Rummy Wallet Balance endpoint (`/api/v1/rummy/wallet/balance/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/rummy/wallet/history/` | IsAuthenticated | Rummy Wallet History endpoint (`/api/v1/rummy/wallet/history/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/call/` | IsAuthenticated | Call endpoint (`/api/v1/teenpatti/call/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/deal/` | IsAuthenticated | Deal endpoint (`/api/v1/teenpatti/deal/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/teenpatti/game-state/` | IsAuthenticated | Game State endpoint (`/api/v1/teenpatti/game-state/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/teenpatti/history/` | IsAuthenticated | Player's Teen Patti settlement history. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/join-room/` | IsAuthenticated | Join Room endpoint (`/api/v1/teenpatti/join-room/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/leave-room/` | IsAuthenticated | Leaves a waiting room. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/pack/` | IsAuthenticated | Pack endpoint (`/api/v1/teenpatti/pack/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/place-bet/` | IsAuthenticated | Place Bet endpoint (`/api/v1/teenpatti/place-bet/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/raise/` | IsAuthenticated | Raise endpoint (`/api/v1/teenpatti/raise/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/teenpatti/result/` | IsAuthenticated | Game Result endpoint (`/api/v1/teenpatti/result/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/teenpatti/rooms/` | IsAuthenticated | Lists active Teen Patti rooms. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/see-cards/` | IsAuthenticated | See Cards endpoint (`/api/v1/teenpatti/see-cards/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/settle-table/` | IsAuthenticated | Settle Table endpoint (`/api/v1/teenpatti/settle-table/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/show/` | IsAuthenticated | Show endpoint (`/api/v1/teenpatti/show/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/teenpatti/side-show/` | IsAuthenticated | Side Show endpoint (`/api/v1/teenpatti/side-show/`). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/users/admin/agents/` | IsAuthenticated, IsAdminRole | List and create agent operators. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `PUT` | `/api/v1/users/admin/agents/<int:agent_id>/` | IsAuthenticated, IsAdminRole | Retrieve and update specific agent. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/admin/agents/<int:agent_id>/toggle-status/` | IsAuthenticated, IsAdminRole | Toggle agent active/inactive status. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/admin/login/` | AllowAny | Admin login endpoint. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/users/admin/users/` | IsAuthenticated, IsAdminRole | List all registered users across the platform. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/admin/users/<int:user_id>/toggle-status/` | IsAuthenticated, IsAdminRole | Toggle user active status. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/agent/change-password/` | IsAuthenticated, IsAgentRole | Changes agent password and clears must_change_password flag. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/agent/login/` | AllowAny | Agent login endpoint returning JWT tokens. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/users/agent/profile/` | IsAuthenticated, IsAgentRole | Retrieves profile of the authenticated agent. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/agent/seamless-token/` | IsAuthenticated, IsAgentRole | Issues a fresh token for the authenticated agent only (never anonymously). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/users/agent/users/` | IsAuthenticated, IsAgentRole | Allows an agent to list their downline players and register new players. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/users/agent/users/<int:user_id>/` | IsAuthenticated, IsAgentRole | Allows an agent to view and update specific player in downline. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/agent/users/<int:user_id>/toggle-status/` | IsAuthenticated, IsAgentRole | Allows an agent to activate/deactivate a downline player. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/change-password/` | IsAuthenticated, IsUserRole | Changes player password and clears must_change_password flag. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/users/game-activity/` | AllowAny | Retrieves unified game activity, stakes paid, wins, and losses for the player. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/login/` | AllowAny | User / Player login endpoint returning JWT tokens. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `PUT` | `/api/v1/users/profile/` | IsAuthenticated, IsUserRole | Retrieves and updates authenticated player profile. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/users/seamless-token/` | IsAuthenticated, IsUserRole | Issues a fresh token for the authenticated player only (never anonymously). | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/wallet/agent/requests/` | IsAuthenticated, IsAgentRole | Returns requests submitted to an agent. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/wallet/agent/requests/<str:request_id>/approve/` | IsAuthenticated, IsAgentRole | Agent approves a user coin request. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `POST` | `/api/v1/wallet/agent/requests/<str:request_id>/reject/` | IsAuthenticated, IsAgentRole | Agent rejects a user coin request. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/wallet/balance/` | IsAuthenticated | Retrieves authenticated user/agent wallet balance. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/wallet/buy-coins/` | IsAuthenticated | Player coin purchase request submission and listing. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET` | `/api/v1/wallet/ledger/` | IsAuthenticated | Retrieves transaction history for authenticated account. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |
| `GET`, `POST` | `/api/v1/wallet/sell-coins/` | IsAuthenticated | Player coin cash-out / selling request submission and listing. | Versioned REST alias (`v1`); direct callers currently use root/legacy aliases or WebSockets |

## 16. WebSocket Real-Time Channels (`ws://`)

- **Why we use WebSockets**: Avoid high-frequency polling lag during live game countdowns, live spot bet totals, instant result declarations, Rummy turns, and notifications.
- **Where configured**: Mounted in `config/asgi.py` with `JWTAuthMiddlewareStack`.

| WebSocket Route | Auth | Why We Use It | Where Used |
| :--- | :--- | :--- | :--- |
| `ws/notifications/` | JWT (`JWTAuthMiddlewareStack`) | Real-time push alerts for coin requests, support tickets, and system notifications | `apps/notifications/routing.py` — Admin & Agent real-time notification listeners |
| `ws/dragon-tiger/<room_id>/` | JWT (`JWTAuthMiddlewareStack`) | Live Dragon Tiger betting ticks, spot bet totals, countdowns, and declared results | `apps/games/dragon_tiger/routing.py` — User Portal (`useDragonTiger.ts`) |
| `ws/casino-manager/live/` | JWT (`JWTAuthMiddlewareStack`) | Real-time broadcast of spot bets, round countdowns, and manager result declarations | `apps/games/dragon_tiger/routing.py` — Casino Manager Portal (`GameSettingsPage.tsx`) & User games |
| `ws/andhra-bhar/<game_id>/` & `ws/game/<game_id>/` | JWT (`JWTAuthMiddlewareStack`) | Live Andar Bahar round card stream and round settlement updates | `apps/games/andhra_bhar/routing.py` — User Portal Andar Bahar table |
| `ws/rummy/room/<room_id>/` & `ws/rummy/game/<game_id>/` | JWT (`JWTAuthMiddlewareStack`) | Turn-by-turn Rummy room lobby, draw/discard events, and game completion | `apps/games/rummy/routing.py` — User Portal Rummy tables |
