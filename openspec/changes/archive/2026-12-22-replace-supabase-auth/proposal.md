# Proposal

## Why

The app is moving off Render, GitHub Pages and Supabase to the owner's own server, `regalek`, where it will be public at `ynab.eforney.com` (follow-up change `deploy-to-coolify`). Supabase is used only for signing in: one admin account, email and password, whose token the backend checks against Supabase's keys. Keeping a third-party account and project just for one login is not worth it, and the login itself is weak for a public app that holds bank transactions and the YNAB and Anthropic keys: it has no second factor and no limit on attempts. The current hosted deployment is unused, so it may stop working while this lands.

## What Changes

- **BREAKING:** Supabase Auth is removed. The backend no longer accepts Supabase tokens, and `SUPABASE_URL`, `SUPABASE_JWT_SECRET`, `ADMIN_USER_ID`, `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` are gone. The hosted GitHub Pages + Render setup stops working until `deploy-to-coolify` serves the frontend and the API from one origin.
- New built-in sign-in for the single admin: username, password and a 6-digit TOTP code from an authenticator app (for example Proton Pass). The error never says which of the three was wrong.
- Credentials are set only through environment variables (`ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `ADMIN_TOTP_SECRET`), which a new command-line helper generates. There is no setup page, sign-up or password change in the app.
- A successful sign-in creates a server-side session, stored in the database, and sends it as an `HttpOnly`, `Secure`, `SameSite=Strict` cookie. The browser no longer holds a bearer token, and the API is reached on the same origin.
- Sessions end on sign-out, after inactivity and after a maximum lifetime. Changing any of the three credentials ends every session.
- Repeated failed sign-ins are limited per client address. Repeated wrong codes after a correct password suspend sign-in for a while and are logged.
- Requests that change data must come from an allowed origin (`ALLOWED_ORIGINS`), in addition to the `SameSite` cookie.
- Every API route except `GET /health` and the sign-in route requires a session. All 62 protected routes already use one auth dependency, which is replaced.
- With authentication on, the API docs (`/docs`, `/redoc`, `/openapi.json`) answer 404, so the public app does not publish its route list. They stay available in local development.
- Local development keeps working without credentials: with no credentials configured and `AUTH_REQUIRED` unset, the API stays open as today. With `AUTH_REQUIRED=true` and missing or malformed credentials, the backend refuses to start.
- Frontend: a new sign-in form (username, password, code), a session check on load, a return to the form whenever the API answers 401, and sign-out through the API. `@supabase/supabase-js` is removed.
- Dependencies: `argon2-cffi` and `pyotp` are added; `python-jose` is removed.

## Capabilities

### New Capabilities

- `admin-authentication`: who may use the app and how: single-admin sign-in with password and TOTP, credential provisioning, sessions and sign-out, attempt limiting, protection of the API, and the local development mode without authentication.

### Modified Capabilities

None. No existing spec describes authentication.

## Impact

- **Backend:**
  - `src/auth.py` rewritten: credential check, sessions, the `verify_token` replacement used by all routes, and the origin check.
  - New routes: `POST /auth/login`, `POST /auth/logout`, `GET /auth/session`.
  - FastAPI's default docs routes replaced by routes that answer 404 when authentication is on.
  - New command-line helper `python -m src.auth_setup`.
  - New Alembic migration for the `auth_sessions` table. The last accepted TOTP time step goes in `app_settings`.
  - `tests/test_auth.py` rewritten.
- **Frontend:**
  - `LoginPage.tsx` gets a code field.
  - `App.tsx` replaces Supabase session handling with `GET /auth/session`.
  - `api/client.ts` drops the `Authorization` header and handles 401.
  - `lib/supabase.ts` removed.
  - `vite.config.ts` no longer requires the Supabase variables.
- **Configuration and docs:**
  - `backend/.env.example`, `frontend/.env.example`, `README.md` and `AGENTS.md` updated.
  - Supabase variables removed from `render.yaml` and `.github/workflows/deploy-frontend.yml`.
  - Retiring Render, Pages and the Supabase project, and moving the data, belong to `deploy-to-coolify`.
- **Operations:**
  - The owner generates the credentials once, saves the password and TOTP secret in the password manager, and sets the three variables on the server.
  - Behind the reverse proxy, attempt limiting relies on the proxy passing the real client address. `deploy-to-coolify` configures this.
