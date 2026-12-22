# Tasks

## 1. Dependencies and session storage

- [x] 1.1 In `backend/requirements.txt`, add pinned `argon2-cffi` (with `argon2-cffi-bindings`) and `pyotp`, and remove `python-jose[cryptography]` (keep `cryptography`, design D10). Verify that `pip install -r requirements.txt` succeeds in a fresh venv and that `grep -rn jose backend/src` finds only `src/auth.py` (rewritten in group 2).
- [x] 1.2 Add the `AuthSession` model (`auth_sessions`: `id` hex SHA-256 primary key, `created_at`, `last_seen_at`, `expires_at`, `credential_fingerprint`, `user_agent` ≤200; design D3) and an Alembic migration with `down_revision = 'e1f2a3b4c5d6'` and a downgrade that drops the table. Verify that `alembic upgrade head` then `alembic downgrade -1` then `alembic upgrade head` succeed on a scratch SQLite file, and that `alembic heads` shows one head.

## 2. Backend authentication

- [x] 2.1 Rewrite `backend/src/auth.py` configuration (design D7):
  - read `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `ADMIN_TOTP_SECRET` and `AUTH_REQUIRED`, and drop the Supabase settings and the `RENDER` shortcut;
  - `validate_auth_config()` fails naming the variable (never its value) for an empty username, a hash that isn't Argon2id, or a secret that isn't base32 of at least 26 characters.

  Verify with new tests in `tests/test_auth.py`: disabled when nothing is set; enabled by one variable alone and then failing on the others; each malformed value fails with its name and without its value in the message.
- [x] 2.2 Implement the credential check (design D2):
  - constant-time username comparison;
  - the Argon2 verify always runs;
  - TOTP with `valid_window=1`;
  - the replay guard through `auth_last_totp_step` in `app_settings` (D4).

  Verify with tests, using `pyotp.TOTP(secret).at(t)` and a frozen time:
  - correct triple accepted;
  - previous-step code accepted;
  - code two steps old refused;
  - same code refused the second time;
  - replay still refused after a new `TestClient` (state read from the database).
- [x] 2.3 Implement sessions (design D3):
  - create a session with a `secrets.token_urlsafe(32)` cookie value, storing only its SHA-256;
  - cookie `__Host-ynab_session` with `HttpOnly; Secure; SameSite=Strict; Path=/`;
  - idle limit of 7 days and absolute limit of 30 days, `last_seen_at` updated at most every 5 minutes;
  - fingerprint check that deletes stale rows;
  - expired rows purged on sign-in.

  Verify with tests (`TestClient(app, base_url="https://testserver")`):
  - cookie attributes;
  - no token in the response body;
  - stored `id` differs from the cookie value;
  - idle and absolute expiry (frozen time);
  - changing `ADMIN_PASSWORD_HASH` makes an existing session 401 and deletes its row.
- [x] 2.4 Add `POST /auth/login`, `POST /auth/logout` and `GET /auth/session` (design D8), and rename `verify_token` to `require_admin` at all 62 call sites in `src/main.py`. Verify with tests:
  - sign-in returns 204 with the cookie and the generic 401 message for each wrong part;
  - sign-out deletes the row, clears the cookie, and the replayed old cookie gets 401;
  - session status for disabled, signed-out and signed-in;
  - `/auth/login` returns 404 when authentication is disabled;
  - `grep -c "Depends(require_admin)" src/main.py` is 62 and `verify_token` no longer appears.
- [x] 2.5 Add a test that walks every route of `app.routes` with authentication enabled and no cookie, and asserts 401 for all but `GET /health`, `POST /auth/login`, `POST /auth/logout` and `GET /auth/session`. Verify that it passes and fails if `Depends(require_admin)` is removed from any route (check once by hand).
- [x] 2.6 Implement the limits (design D4, D5):
  - per-client failures in memory, 5 within 15 minutes, giving 429;
  - global "password right, code wrong" timestamps in `app_settings` (`auth_code_failures`), 5 within an hour suspending all sign-ins for an hour, each attempt logged as a warning without credentials.

  Verify with tests:
  - 6th attempt from one address gets 429 even with correct credentials;
  - another address still signs in;
  - after 5 wrong codes with the right password, a correct sign-in gets 429 for an hour, also with a new `TestClient`, and works again after the hour (frozen time);
  - the log records contain neither the password nor the code.
- [x] 2.7 Add the origin-check middleware (design D6): when authentication is enabled, refuse non-GET/HEAD/OPTIONS requests with 403 unless `Origin` (or the origin of `Referer`) is in `ALLOWED_ORIGINS`. Verify with tests:
  - POST with `Origin: https://evil.example` gets 403 and changes nothing, also for `/auth/login`;
  - POST with an allowed origin works;
  - POST without either header gets 403;
  - GET is unaffected;
  - with authentication disabled, existing tests still pass without sending `Origin`.
- [x] 2.8 Add `backend/src/auth_setup.py` (`python -m src.auth_setup`, design D1):
  - asks for the username (default `admin`) and the password twice with `getpass`;
  - prints the base32 secret and the `otpauth://` link;
  - asks for a current code;
  - prints the three values single-quoted only if the code verifies.

  Verify with tests that drive it with monkeypatched `getpass`/`input` and a frozen time: success prints values that pass `validate_auth_config()` and sign in through the API; a wrong code and mismatched passwords print no values; the plain password never appears in the output.
- [x] 2.9 Update `backend/.env.example` (the three variables, `AUTH_REQUIRED`, the `$` quoting note, Supabase lines removed) and remove `SUPABASE_URL` and `ADMIN_USER_ID` from `render.yaml`. Verify by reading the files, and check that `grep -rni supabase backend/` finds nothing outside `venv/`.
- [x] 2.10 Hide the API docs when authentication is enabled (design D8): turn off FastAPI's default docs routes and serve `/docs`, `/redoc` and `/openapi.json` through routes that depend on `hide_when_auth_enabled`. Verify with tests: with authentication on, all three answer 404 before and after sign-in; without it, the schema lists the API routes and both pages load; the route walk expects 404 from the docs routes and fails if the guard is removed from one (check once by hand).

## 3. Frontend

- [x] 3.1 Remove `@supabase/supabase-js` (`pnpm remove`) and `src/lib/supabase.ts`. In `api/client.ts`:
  - drop `getAuthHeaders` and set `credentials: 'same-origin'` on `request()` and `uploadCSV`;
  - call a registered `onUnauthorized` handler on any 401;
  - add `fetchSession`, `login(username, password, code)` and `logout()`.

  Verify that `pnpm run build` passes and `grep -rn supabase frontend/src` finds nothing.
- [x] 3.2 Rework `App.tsx` (design D9):
  - check the session on load;
  - show the loader, `LoginPage` or the app;
  - register `onUnauthorized` to clear the query cache and show the form;
  - sign out through `logout()`, with the sign-out button shown only when authentication is enabled.

  Rework `LoginPage.tsx` with username, password and code fields (`autocomplete` `username` / `current-password` / `one-time-code`, `inputMode="numeric"`), showing the server message for 401 and 429. Verify in the running app (`./dev.sh`) with credentials in `backend/.env`:
  - sign-in works;
  - a wrong code shows the generic message;
  - deleting the `auth_sessions` row and clicking anything returns to the form with no data left on screen;
  - sign-out returns to the form;
  - without credentials, the app opens directly with no sign-out button.
- [x] 3.3 Update `vite.config.ts` to stop requiring `VITE_SUPABASE_*` in production, `frontend/.env.example`, and `.github/workflows/deploy-frontend.yml` to drop the two Supabase secrets. Verify that `VITE_API_URL=https://api.example.com VITE_BASE_PATH=/ynab-flow/ pnpm run build` passes and `pnpm run lint` is clean.

## 4. Documentation and checks

- [x] 4.1 Update `README.md` and `AGENTS.md`:
  - replace the Supabase hosting and auth sections with the built-in sign-in (helper, the three variables, `AUTH_REQUIRED`, `ALLOWED_ORIGINS` and the `Origin` requirement for scripted calls, recovery by regenerating credentials);
  - note that hosting moves in `deploy-to-coolify`;
  - update the placeholder build command in `AGENTS.md`.

  Verify that `grep -rni supabase README.md AGENTS.md docs/` only finds the line pointing to the follow-up migration, if any.
- [x] 4.2 Run `cd backend && pytest tests/ -v`, then `cd frontend && pnpm run lint`, `pnpm run test:flow` and the placeholder build from `AGENTS.md`. Verify that all pass.
- [x] 4.3 End to end with the real helper: run `python -m src.auth_setup`, add the secret to an authenticator, put the values in `backend/.env`, start `./dev.sh`, and sign in with a live code. Then remove the values. Verify that sign-in works with credentials and that the app reopens without a form once they are removed.

## Workflow follow-up

- Open a pull request from `feat/replace-supabase-auth` to `main`, and merge it once reviewed (the hosted Pages + Render app stops working, as accepted).
- Archive the change and sync `admin-authentication` into `openspec/specs/`.
- Owner: run the helper for real, save the username, password and TOTP secret in Proton Pass, and keep the three values for `deploy-to-coolify`.
