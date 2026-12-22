# YNAB Flow

A local-first web application that ingests bank CSVs, syncs historical YNAB transactions, learns from prior assignments, and predicts the best Payee and Category for each new transaction.

## Getting Started

This application consists of two parts: a Python backend and a React frontend. Both need to be running simultaneously during development.

### Quick start (both servers)

```bash
./dev.sh
```

This applies database migrations, then starts the backend (http://localhost:8000) and the frontend (http://localhost:5173). Press Ctrl+C to stop both. On a first run it also creates the backend virtualenv and installs the frontend dependencies. Copy `backend/.env.example` to `backend/.env` and set `YNAB_API_KEY` first. To run the servers separately, use the steps below.

### 1. Running the Backend

The backend is built with FastAPI and uses SQLite.

```bash
cd backend

# Activate the virtual environment
source venv/bin/activate

# Install the backend dependencies
pip install -r requirements.txt

# Start the development server
fastapi dev src/main.py
```

The backend API will be available at `http://localhost:8000`. You can view the API documentation at `http://localhost:8000/docs` while sign-in is off.

### 2. Running the Frontend

The frontend is a React application built with Vite and TypeScript. Open a **new terminal window** to run the frontend alongside the backend.

```bash
cd frontend

# Install dependencies (only required the first time)
pnpm install

# Start the Vite development server
pnpm run dev
```

The frontend application will be available at `http://localhost:5173`.

## Sign-in

Sign-in is built in: one admin account with a password and a 6-digit one-time code from an authenticator app (for example Proton Pass). There is no sign-up page; the credentials live only in the backend's environment.

- **Local development needs nothing.** With none of the settings below, every API route is open and the app shows no sign-in form.
- **To turn it on**, generate the credentials:

  ```bash
  cd backend && source venv/bin/activate
  python -m src.auth_setup
  ```

  The helper asks for a username and a password (twice), shows a new secret and an `otpauth://` setup link for the authenticator, checks one code from it, and prints `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` and `ADMIN_TOTP_SECRET`. Save the password and the secret in your password manager, and put the three lines in `backend/.env` or the server's environment. Keep the single quotes, because the hash contains `$` characters; in Coolify, mark the variable as literal. Setting any of the three turns sign-in on, and the backend refuses to start until all three are valid. On a server, also set `AUTH_REQUIRED=true`, so that missing credentials stop the backend instead of leaving it open.
- **Sessions** are kept by the server and sent as an HttpOnly, Secure, SameSite=Strict cookie, so the frontend and the API must share one origin. A session ends on sign-out, after 7 days without use, or 30 days after sign-in.
- **Limits:** 5 failed sign-ins from one address within 15 minutes block that address for 15 minutes. 5 sign-ins within an hour with the right password but a wrong code suspend every sign-in for an hour, and each is logged as a warning: if that was not you, replace the credentials.
- **Origins:** with sign-in on, requests that change data (POST, PUT, PATCH, DELETE) must carry an `Origin` header, or failing that a `Referer`, from `ALLOWED_ORIGINS`. Browsers do this on their own; scripts calling the API must set the header.
- **API docs:** with sign-in on, `/docs`, `/redoc` and `/openapi.json` answer 404, signed in or not, so the public app does not publish its route list. They work in local development without credentials.
- **Recovery** (lost authenticator, leaked password): run the helper again and replace the three values. Every existing session ends.

## Hosting

Hosting is moving to one container that serves the frontend and the API from the same origin (OpenSpec change `deploy-to-coolify`). The earlier GitHub Pages + Render + Supabase setup no longer works: its Supabase sign-in is gone, and the session cookie needs a single origin. `render.yaml` and the Pages workflow stay until that change removes them.

A hosted backend needs:

- `DATABASE_URL` (PostgreSQL) and `YNAB_API_KEY`;
- `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `ADMIN_TOTP_SECRET` and `AUTH_REQUIRED=true` (see Sign-in);
- `ALLOWED_ORIGINS` set to the app's origin, without a path or trailing slash;
- optionally `SETTINGS_ENCRYPTION_KEY`, to enter the Claude API key in the app (Settings → AI) instead of the environment. Generate it with
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and keep it, or a saved key must be entered again.

Run `alembic upgrade head` before starting the API. ML models are rebuilt from synced history at startup, or with **Train** in Settings after the first history sync.

For a local production build, set `VITE_API_URL` (see `frontend/.env.example`) and run `pnpm run build`; production builds fail without it.
