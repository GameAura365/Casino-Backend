# Real Money Rummy Backend API & WebSocket Documentation

## Authentication
All REST endpoints require a valid JWT Bearer token:
`Authorization: Bearer <access_token>`

## REST Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET`  | `/api/rummy/rooms/` | List available Rummy rooms |
| `POST` | `/api/rooms/join` | Validate balance, deduct bet, join/create waiting session |
| `POST` | `/api/game/start` | Deal 13 cards securely and start 30s turn timer |
| `POST` | `/api/game/draw-card` | Draw 1 card from `closed` or `open` pile |
| `POST` | `/api/game/discard-card` | Discard 1 card and advance turn |
| `POST` | `/api/game/declare` | Validate 13-card Rummy declaration and settle winnings |
| `POST` | `/api/game/drop` | Drop from active game (20 pts first drop / 40 pts middle drop) |
| `GET`  | `/api/game/status?game_id=<uuid>` | Get live game state, remaining timer, and player's hand |
| `GET`  | `/api/game/result?game_id=<uuid>` | Get final winner, winning amount, and scores |
| `GET`  | `/api/wallet/balance` | Get user's available and locked coin balance |
| `GET`  | `/api/wallet/history` | Get user's wallet transaction ledger |

## WebSocket Endpoints
- `ws://<host>/ws/rummy/room/<room_id>/?token=<jwt>`
- `ws://<host>/ws/rummy/game/<game_id>/?token=<jwt>`

### WebSocket Events
`room_joined`, `game_started`, `card_distributed` (private per-user), `turn_changed`, `timer_updated`, `card_drawn`, `card_discarded`, `player_declared`, `game_completed`, `wallet_updated`.

## Error Codes
- `ROOM_NOT_FOUND` (404)
- `GAME_NOT_FOUND` (404)
- `ROOM_FULL` (409)
- `INVALID_BET` (400)
- `INSUFFICIENT_BALANCE` (402)
- `INVALID_GAME_STATE` (409)
- `NOT_YOUR_TURN` (403)
- `INVALID_CARD_ACTION` (400)
- `INVALID_DECLARATION` (400)

