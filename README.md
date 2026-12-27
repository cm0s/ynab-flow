# YNAB Flow

A web application that ingests bank CSVs, syncs historical YNAB transactions, learns from prior assignments, and predicts the best Payee and Category for each new transaction.

## Where the data lives

Since 23 December 2026 the real data is in the hosted app at https://ynab.eforney.com, in its PostgreSQL database on the server, backed up nightly. Use the hosted app for everyday work (see [Hosting](#hosting)).

A local `backend/ynab_flow.db` is a sandbox for development. Nothing in it reaches the hosted app, and nothing is copied back. It still uses the real YNAB budget through `YNAB_API_KEY`, though: sending an import from the local app creates real transactions in YNAB. The hosted app then sees them only as synced YNAB transactions, without their import history.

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

The hosted app is one container image, built from the `Dockerfile` at the repository root (OpenSpec change `deploy-to-coolify`). It serves the built frontend at `/` and the API under `/api` from one origin, which the session cookie and the origin check need. `uvicorn src.server:app` is the entry point; local development keeps `src.main:app` behind the Vite proxy.

- **One process.** The sign-in limits and job locks live in memory, so the container runs a single Uvicorn worker.
- **Start-up:** the container runs `alembic upgrade head`, then the server. With `AUTH_REQUIRED=true` and missing or malformed credentials it stops instead of starting open.
- **Health and revision:** `/api/health` answers without a session with `{"status": "ok", "revision": "<commit>"}`. The image sets the revision from the build argument `APP_REVISION`.
- **Behind a reverse proxy:** set `FORWARDED_ALLOW_IPS` to the proxy's address or subnet, so that sign-in limits and logs see the visitor's address. Without it, a forwarded address is ignored.
- **Models:** `/app/models` holds the trained models; mount a persistent volume there.

Build and try the image locally:

```bash
docker build --build-arg APP_REVISION=$(git rev-parse HEAD) -t ynab-flow:local .
docker run --rm -p 127.0.0.1:8080:8000 -e DATABASE_URL=sqlite:////tmp/ynab.db ynab-flow:local
curl http://127.0.0.1:8080/api/health
```

Without sign-in settings the container runs open, like local development: only for trying it out on this machine.

A hosted container needs:

- `DATABASE_URL` (PostgreSQL) and `YNAB_API_KEY`;
- `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH`, `ADMIN_TOTP_SECRET` and `AUTH_REQUIRED=true` (see Sign-in);
- `ALLOWED_ORIGINS` set to the app's origin, without a path or trailing slash, and `FORWARDED_ALLOW_IPS`;
- optionally `SETTINGS_ENCRYPTION_KEY`, to enter the Claude API key in the app (Settings → AI) instead of the environment. Generate it with
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` and keep it, or a saved key must be entered again.

ML models are rebuilt from synced history at startup when the active version's files are missing, or with **Train** in Settings after the first history sync.

The earlier hosting (frontend on GitHub Pages, backend on Render, sign-in with Supabase) was retired by this change; nothing in the repository configures it any more.

### Moving the local data to the server

`python -m src.tools.copy_database` copies a local SQLite database into the hosted PostgreSQL database once. It refuses, and writes nothing, when:

- the two databases are at different schema versions;
- the target already holds app data;
- a value would not fit the target, for example a NUL character, which PostgreSQL text columns cannot hold.

Sign-in sessions and sign-in state stay behind. It prints the row count of every table in both databases and fails if any differ.

1. **Bring the local database to the latest schema.** From `backend/`, run `alembic upgrade head`. The hosted database gets its schema from the first deployment, which runs the same command.
2. **Stop the hosted app**, so nothing writes while the copy runs.
3. **Open a tunnel** to the database port on the server. The database listens only on the server's loopback address.
   ```bash
   ssh -N -L 15432:127.0.0.1:5432 <server>
   ```
4. **Put the target URL in a file only you can read.** The command never takes it on the command line, and never prints the password.
   ```bash
   install -m 600 /dev/null ~/ynab-target-url
   # edit the file: postgresql://ynab:<password>@127.0.0.1:15432/ynab
   ```
5. **Run the copy** from `backend/`, then delete the file:
   ```bash
   ./venv/bin/python -m src.tools.copy_database --source ynab_flow.db --target-file ~/ynab-target-url
   shred -u ~/ynab-target-url
   ```
   Without `--target-file`, the command reads `TARGET_DATABASE_URL`, or asks for the URL without echoing it.
6. **Copy the models into the models volume** before starting the app. On startup the app retrains the active version when its files are missing, which takes a while and gives a different model. The app image itself can unpack them:
   ```bash
   tar -C models -cf - . | ssh <server> docker run --rm -i --user root -v <models volume>:/app/models \
     --entrypoint sh <app image> -c "'tar -xf - -C /app/models && chown -R 10001:10001 /app/models'"
   ```
7. **Start the app** and check the plans, imports, receipts and spending views.

From then on the hosted database is the real one. The laptop database is a sandbox.
