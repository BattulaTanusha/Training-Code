# Atlas JWT access + refresh token authentication

This update adds short-lived JWT access tokens and rotating opaque refresh tokens.
Both tokens are kept in frontend JavaScript memory. The backend stores active
session metadata and SHA-256 hashes of current/previous refresh tokens in
`app.state.auth_sessions` (process memory only).

## Token lifecycle

- `POST /auth/login`: verifies the configured demo credentials and returns an
  access JWT (10 minutes by default) plus a random refresh token (7 days by default).
- Protected API calls use `Authorization: Bearer <access_token>`.
- When an API call returns 401, `authorizedFetch` calls `POST /auth/refresh`,
  rotates the refresh token, and retries the original request once.
- `POST /auth/refresh`: the previous refresh token becomes invalid and a new
  refresh token is returned. Reuse of a previously rotated token revokes that
  session.
- `POST /auth/logout`: revokes the active backend session and frontend clears
  both tokens.
- A browser reload clears both in-memory frontend tokens. The user signs in
  again; this is intentional because no browser persistence is used.

## Backend in-memory state

`app.state.auth_sessions` is keyed by session ID. Each value stores username,
refresh-session expiry, the current refresh-token hash, and hashes of refresh
tokens already rotated. Raw refresh tokens are never stored on the backend.
`app.state.auth_lock` protects updates. This works for local development and a
single API process; it is not shared between workers or replicas and is cleared
when the process restarts.

## Configuration

From the repository root, copy `backend/.env.example` to `backend/.env` and
change the demo password and JWT secret.
The secret must contain at least 32 characters.

```powershell
$env:ATLAS_AUTH_USERNAME = "atlas"
$env:ATLAS_AUTH_PASSWORD = "change-this-password"
$env:ATLAS_JWT_SECRET = "replace-with-a-random-secret-at-least-32-characters"
$env:ATLAS_ACCESS_TOKEN_MINUTES = "10"
$env:ATLAS_REFRESH_TOKEN_DAYS = "7"
```

Install/update Python dependencies and regenerate the lockfile from `backend/`:

```powershell
Set-Location backend
uv lock
uv sync --group dev
```

Start the API:

```powershell
Set-Location backend
uv run uvicorn atlas.api.app:app --reload --port 8000
```

In another terminal:

```powershell
cd frontend
npm install
npm run dev
```

For the container deployment, configure the same values in `backend/.env` and run
from the repository root:

```powershell
docker compose up --build
```

## Endpoints

| Method | Endpoint | Authentication |
|---|---|---|
| POST | `/auth/login` | Username/password body |
| POST | `/auth/refresh` | Refresh-token body |
| GET | `/auth/me` | Access JWT |
| POST | `/auth/logout` | Access JWT |
| POST | `/chat/stream` | Access JWT |

## Security and scope

- The frontend route guard is a navigation/UX feature; FastAPI's JWT dependency
  is the actual security boundary for `/chat/stream`.
- Refresh tokens are opaque, random bearer credentials. They are not JWTs and
  must be treated as secrets.
- In-memory refresh sessions are single-process only. Use Redis or a database
  for multiple workers/replicas and persistence across restarts.
- The demo login compares one configured username/password. For production,
  use a user store with password hashing, rate limiting, HTTPS, key rotation,
  audit logging, and an established identity provider where appropriate.
- JavaScript-memory storage avoids persistence across reloads but does not
  protect tokens from malicious same-origin JavaScript (XSS).
- If the browser reloads, the user signs in again because both tokens are
  intentionally lost. If you later want silent login across reloads, use a
  Secure, HttpOnly, SameSite refresh-token cookie rather than localStorage.
