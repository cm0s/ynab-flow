# Proposal

## Why

Since `replace-supabase-auth`, the old GitHub Pages + Render + Supabase deployment no longer works, and the app is used only on the owner's laptop. That is where the real data lives (`backend/ynab_flow.db`), and receipts can be fetched only while the laptop runs Proton Mail Bridge. The `regalek` server is ready to host apps (regalek-infra, `app-hosting`, `app-database`, `backup-recovery`). Running the app there makes it reachable from any device at `https://ynab.eforney.com`, puts its data under the server's nightly backups, and lets receipts be fetched without the laptop.

## What Changes

- **One container, one origin.** A single image, `ghcr.io/cm0s/ynab-flow`, serves the built frontend at `/` and the API under `/api`, so the session cookie and the origin check work without CORS. The container applies database migrations on start and runs one server process.
- **Runs on `regalek` through Coolify**, following the regalek-infra "Add an app" runbook:
  - PostgreSQL database `ynab` on the shared server;
  - a persistent volume for the ML models;
  - sign-in required (`AUTH_REQUIRED=true` and the three `ADMIN_*` values);
  - `ALLOWED_ORIGINS=https://ynab.eforney.com`.
- **Real client addresses:** the server trusts forwarded headers only from the reverse proxy, so the per-address sign-in limit counts each visitor separately.
- **Deployments from CI.** On every push to `main`, a GitHub Actions workflow runs the tests, publishes the image for that commit, points the release tag at it and asks Coolify to deploy over the tailnet. It then waits until the health check reports the new revision. Rolling back means pointing the release tag at an earlier commit's image.
- **Local data carried over once.** A new command copies every table from the local SQLite database into the empty PostgreSQL database, except sign-in sessions. It checks every value first, then compares row counts. The ML model files are copied into the models volume. After the switch, the server holds the real data, and the laptop copy becomes a development sandbox.
- **Proton Mail Bridge on the server**, in its own container next to the app:
  - built by CI from Proton's official source at a pinned version (Proton publishes no container image);
  - signed in once by the owner over SSH, for both household mailboxes;
  - its sign-in data kept on a persistent volume;
  - IMAP reachable only on the server's private container network, and SMTP not reachable from outside its container;
  - the app connects with STARTTLS and checks Bridge's certificate against a pinned copy. The app already supports this through `BRIDGE_CERT_PATH`.
- **BREAKING:** the old hosting is retired:
  - `render.yaml`, the GitHub Pages workflow and `frontend/.env.production` are deleted;
  - `VITE_API_URL` is no longer required, because the frontend calls `/api` on its own origin;
  - after the new app is verified, the owner deletes the Render service, the Pages site, the Supabase project and the old repository secrets.
- **regalek-infra:** in a separate pull request there, the inventory records the app, the Bridge and their volumes, `ynab` joins the nightly backup list, and the runbook's CI sketch points to the workflow verified here.

## Capabilities

### New Capabilities

- `production-hosting`: how the app runs on the owner's server: a single origin for the app and API, the deployment pipeline with its health and revision check, the runtime configuration (sign-in required, real client addresses), persistent model storage, the Bridge service for receipt fetching, and the one-time copy of local data.

### Modified Capabilities

- `receipt-ingestion`: the Bridge no longer has to run on the same machine. A Bridge reached over a private network is accepted when its certificate matches the configured copy, and credentials come from the server's configuration.

## Impact

- **Backend:**
  - new ASGI entry point that serves `/api` from the existing app and the frontend files everywhere else;
  - the health check reports the running revision;
  - new copy command, with tests.
- **Frontend:** `vite.config.ts` no longer requires `VITE_API_URL`. `api/client.ts` already defaults to `/api`.
- **New files:**
  - `Dockerfile` and `.dockerignore`;
  - the Bridge image under `deploy/bridge/`;
  - workflows `.github/workflows/deploy.yml` and `.github/workflows/bridge-image.yml`.
- **Removed:** `render.yaml`, `.github/workflows/deploy-frontend.yml`, `frontend/.env.production`.
- **Docs:** README hosting section, AGENTS.md deployment notes, and the `.env.example` comments for Bridge on the server.
- **Server (`regalek`), through Coolify:**
  - project `ynab` with two resources, the app and the Bridge;
  - volumes for the models and the Bridge data;
  - database and role `ynab`, added to the nightly backup list;
  - a deploy token scoped to the app.
- **GitHub:** repository secrets `COOLIFY_DEPLOY_TOKEN`, `TS_OAUTH_CLIENT_ID` and `TS_OAUTH_SECRET`, and variables `COOLIFY_API` and `COOLIFY_APP_UUID`. GHCR packages `ynab-flow` and `proton-bridge`.
- **Owner actions** (credentials and consoles):
  - the database password;
  - the Bridge sign-in for both Proton accounts (the partner's account needs the partner's sign-in);
  - the secret values in Coolify and GitHub;
  - deleting the old Render, Pages and Supabase resources.
- **Other repository:** a separate pull request in `cm0s/regalek-infra` (`docs/inventory.md`, `docs/runbooks/add-an-app.md`).
