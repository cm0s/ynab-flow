# Design

## Context

See proposal.md - Why. Current state that shapes the approach:

- **Backend:** `src/main.py` builds the FastAPI `app`, with startup handlers such as `recover_interrupted_writes` registered through `@app.on_event("startup")`. The API has no path prefix: in development, Vite proxies `/api/*` to `127.0.0.1:8000` and strips `/api`. `frontend/src/api/client.ts` already uses `/api` when `VITE_API_URL` is unset. The frontend has no client-side routes.
- **Sign-in (from `replace-supabase-auth`):**
  - `AUTH_REQUIRED=true` makes missing or malformed credentials stop the import of `src.main`;
  - the per-address limit uses `request.client.host`;
  - `/health` is open;
  - the API docs answer 404 when sign-in is on.
- **Data:**
  - `src/database.py` reads `DATABASE_URL` (default `sqlite:///ynab_flow.db`);
  - migrations are Alembic, at head `a7b8c9d0e1f2`, and the old Render service ran `alembic upgrade head` on PostgreSQL;
  - the real data is `backend/ynab_flow.db`, 19 MB in 23 tables (19,272 transactions, 3,246 receipts).
- **Models:** `ml_classifier.MODEL_DIR` is `backend/models`, 134 MB holding 6 registered versions and an `ACTIVE` pointer. Training writes there. Evaluation reports go to `backend/reports/` from a command-line tool only.
- **Receipts:**
  - `BRIDGE_IMAP_HOST`, `BRIDGE_IMAP_PORT`, `BRIDGE_CERT_PATH`, and `BRIDGE_MAILBOXES=me,partner` with `BRIDGE_<LABEL>_USER/PASSWORD`;
  - with `BRIDGE_CERT_PATH` set, `src/mail/imap_source.py` verifies Bridge's certificate against that file (no hostname check). Without it, only a loopback Bridge is allowed;
  - a changed UID validity triggers a rescan without duplicates (spec `receipt-ingestion`).
- **Platform (regalek-infra specs and `docs/runbooks/add-an-app.md`):**
  - Coolify v4 with Traefik terminates HTTPS;
  - apps run from GHCR images with a `:production` release tag, and CI deploys through the Coolify API over the tailnet;
  - PostgreSQL 18 is reachable at host `ppx7z0zmlinpwgjckdbbfpce` on the `coolify` Docker network, with one database and role per app;
  - nightly per-database dumps; the Hetzner daily backup covers Docker volumes;
  - Coolify runs health checks inside the container with `curl` or `wget`.
- **Proton Mail Bridge:**
  - Proton publishes no container image. Bridge is open source (`github.com/ProtonMail/proton-bridge`) and also ships as a signed `.deb`;
  - it listens on `127.0.0.1` only (IMAP 1143, SMTP 1025);
  - it needs a keychain for its vault key, which on a headless Linux system is `pass` with a GPG key;
  - signing in is interactive (password, 2FA), through its CLI;
  - it creates a self-signed certificate (`cert.pem`) in its configuration directory.

## Goals / Non-Goals

**Goals:**
- One image and one process for the app, matching the runbook's single-image model.
- Every step that touches a secret is done by the owner, or reads the secret from a file without printing it.
- A full rehearsal on the laptop (PostgreSQL 18 in Docker, the real image, a copy of the real data) before anything changes on the server.

**Non-Goals:**
- Several replicas or workers. The sign-in limits and the job locks live in memory and assume one process.
- Running the test suite against PostgreSQL in CI. The rehearsal and the hosted smoke checks cover PostgreSQL behavior for now.
- Receipt fetching on a schedule. It stays on demand, as today.
- Keeping the laptop and server databases in sync. After the copy, the server is the only real copy.

## Decisions

### D1. One ASGI entry point that splits on `/api`
`src/server.py` defines a small ASGI app, run by Uvicorn as `src.server:app`:
- `http` requests whose path starts with `/api/` (or is `/api`) go to the existing FastAPI app, with `/api` moved from `path` to `root_path`;
- `lifespan` events go to the FastAPI app, so its startup handlers run;
- everything else goes to a static-files app over the built frontend, which returns `index.html` for paths with no matching file.

The FastAPI app and its tests stay unchanged. Locally, `uvicorn src.main:app` keeps working behind the Vite proxy.

*Alternatives:*
- **`Mount("/api", app)` in a parent Starlette app.** Starlette does not run the lifespan of mounted apps, so the startup handlers would be skipped.
- **nginx or Caddy in the container.** A second process and its config, for what about thirty lines of Python do.
- **Serving the API at the root.** Development uses `/api`, and API paths such as `/plans` could clash with frontend files.

### D2. Container image
A multi-stage `Dockerfile` at the repository root:
1. **Frontend stage:** Node 22 with pnpm runs `pnpm install --frozen-lockfile` and `pnpm run build` with `VITE_BASE_PATH=/` and no `VITE_API_URL`.
2. **Final stage:** `python:3.12-slim` (the Python version in `render.yaml`):
   - adds `curl` for Coolify's health check;
   - installs `backend/requirements.txt`, copies `backend/` to `/app` and the built frontend to `/app/static`;
   - runs as a non-root user.

The command is `alembic upgrade head && uvicorn src.server:app --host 0.0.0.0 --port 8000 --proxy-headers`. Uvicorn runs one worker by default, and reads the trusted proxy addresses from the `FORWARDED_ALLOW_IPS` environment variable (default `127.0.0.1`), so the subnet is set in Coolify rather than baked into the image (D9).

`APP_REVISION` is a build argument (the commit SHA), stored in the image's environment and returned by `/health` as `{"status": "ok", "revision": "<sha>"}`. Locally it is `dev`.

`vite.config.ts` drops the `VITE_API_URL` requirement. `.dockerignore` keeps out:
- `backend/venv`, `node_modules` and `frontend/dist`;
- `backend/.env` and `*.db`;
- `backend/models` and `backend/reports`;
- `.git`, the CSV exports at the repository root, and `openspec/`.

*Alternative:* **Alpine images.** scikit-learn and numpy wheels are built for glibc; Alpine would compile them.

### D3. Coolify layout
Project `ynab`, environment `production`, following `add-an-app.md`.

**Application `ynab`:**
- Docker Image `ghcr.io/cm0s/ynab-flow:production`, port 8000;
- domain `https://ynab.eforney.com`, health check `/api/health`;
- persistent storage `ynab-models` at `/app/models`, the `MODEL_DIR` inside the image;
- a file mount `/app/bridge/cert.pem` with Bridge's public certificate (D5).

Task 6.5 created it:
- UUID `uue9pmzrogpf3s3qo15vllsy`;
- Docker volume `uue9pmzrogpf3s3qo15vllsy-ynab-models`;
- the domain set to **Noindex**, so Traefik adds `X-Robots-Tag: noindex, nofollow`;
- a health-check start period of 30 seconds, because migrations run before Uvicorn starts.

Its first deployment migrated the empty database to head and wrote no rows. The startup checks write nothing when there is no plan and no model file, which keeps the target empty for the copy (D6).

Its environment:

| Kind | Variables |
|---|---|
| Owner's secrets, from the password manager | `DATABASE_URL`, `YNAB_API_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD_HASH` (marked literal), `ADMIN_TOTP_SECRET`, `BRIDGE_ME_USER`, `BRIDGE_ME_PASSWORD`, `BRIDGE_PARTNER_USER`, `BRIDGE_PARTNER_PASSWORD`, and `ANTHROPIC_API_KEY` or `SETTINGS_ENCRYPTION_KEY` |
| Plain settings | `AUTH_REQUIRED=true`, `ALLOWED_ORIGINS=https://ynab.eforney.com`, `FORWARDED_ALLOW_IPS=10.0.1.0/24,fd52:d31c:94f5::/64`, `BRIDGE_MAILBOXES=me,partner`, `BRIDGE_IMAP_HOST=ynab-proton-bridge`, `BRIDGE_IMAP_PORT=11143`, `BRIDGE_CERT_PATH=/app/bridge/cert.pem`, and the local values of `BRIDGE_FOLDERS`, `BRIDGE_FETCH_SINCE_DAYS` and the `AI_*` settings |

**Application `proton-bridge`:**
- Docker Image `ghcr.io/cm0s/proton-bridge:<bridge version>`;
- no domain, no published port, health check off;
- persistent storage `ynab-bridge` at the Bridge user's home directory;
- the app reaches it over the `coolify` network by a stable hostname.

Task 6.1 checked which name stays the same across redeployments:
- Coolify names the container `<uuid>-<deployment time>`, and that name is its only default alias on the network, so it changes with every deployment;
- the bare UUID does not resolve.

So the resource gets the network alias `ynab-proton-bridge`, set in Coolify's own networking settings, and `ynab-proton-bridge:11143` answered before and after a redeploy. Other facts from that task:
- resource UUID `zrbu1slcjl4hqsukbcewwgxt`;
- Docker volume `zrbu1slcjl4hqsukbcewwgxt-ynab-bridge`;
- the generated `sslip.io` domain removed;
- no port published on the host.

Coolify redeploys with a rolling update: it starts the new container about 5 seconds before it removes the old one. Both use the same volume, and Bridge allows one instance per volume. So the entrypoint's `run` mode waits for the old instance's lock, for up to 2 minutes, before starting Bridge. Before that change the new container exited and Docker restarted it until the old one was gone.

*Alternatives:*
- **One Docker Compose resource holding both services.** It gives a private network, but it departs from the runbook's image-and-release-tag model, and every app deployment would also restart the Bridge.
- **Bridge inside the app container.** The app would then hold Bridge's Proton session tokens, not just its IMAP password.

### D4. Bridge image built from Proton's source
`deploy/bridge/Dockerfile`:
1. **Build stage:** checks out `ProtonMail/proton-bridge` at a pinned release tag, checks that the tag resolves to the commit recorded next to it, and runs `make build-nogui`. This gives the Bridge binary without the Qt GUI.
2. **Runtime stage:** Debian slim with `pass`, `gnupg`, `socat` and `ca-certificates`, running as a non-root `bridge` user.

The entrypoint has two modes:
- **`init`** (one time, interactive): creates a GPG key with no passphrase, runs `pass init` with it, then starts `bridge --cli` so the owner can run `login` for each account and `info` to read the IMAP credentials.
- **Default:** starts `bridge --noninteractive` and `socat TCP-LISTEN:11143,fork,reuseaddr TCP:127.0.0.1:1143`. Only IMAP is forwarded, so SMTP stays on the container's loopback.

`bridge-image.yml` builds and pushes `ghcr.io/cm0s/proton-bridge:<version>` when `deploy/bridge/**` changes, or on manual dispatch. The Bridge resource is redeployed by hand when its version changes.

*Alternatives:*
- **A community image.** It would mean running someone else's build of a program that holds both mailboxes' sessions.
- **Proton's signed `.deb`.** Official too, but it pulls in the Qt GUI libraries (several hundred MB), and its built-in self-update can't work in an image.

### D5. Signing in to Bridge and trusting its certificate
1. The owner stops the `proton-bridge` resource.
2. Over SSH, the owner runs the image in `init` mode once, with the `ynab-bridge` volume mounted.
3. In the Bridge CLI, they sign in to the `me` account and to the `partner` account (the partner provides their password and 2FA code). `info` then shows each account's IMAP user name and Bridge password.
4. The owner enters those four values in the app's environment, then starts the resource.

The public `cert.pem`, printed by the image's `cert` mode (Bridge v3 keeps it in its vault), goes into the app's file mount. Its private key never leaves the Bridge container. The app keeps pinning it as it does today: `check_hostname=False`, with that file as the only trusted CA. That is why the hostname in `BRIDGE_IMAP_HOST` does not need to match the certificate.

Task 6.3 checked this from the app image on the `coolify` network. The certificate exported then:
- has subject `CN=127.0.0.1`;
- is valid until 18 December 2046;
- has SHA-256 fingerprint `34:07:C4:96:68:E2:77:6E:E9:81:80:E0:74:B5:57:68:55:A5:DA:29:1E:3C:9F:8B:E6:2F:4C:D5:8E:96:F4:0B`.

STARTTLS to `ynab-proton-bridge:11143` gave TLS 1.3 when that certificate was the only trusted one. With the system CAs only, it was refused (`CERTIFICATE_VERIFY_FAILED`).

The vault key sits in `pass`, in the same volume as the vault. That protects nothing at rest, so the protection is the server's: root only, and Hetzner backups behind 2FA. See Risks.

### D6. Copy command for the local database
`python -m src.tools.copy_database --source <sqlite path> [--target-file <file>]`. The target connection string is read from a file only its owner can read (`--target-file`), from the `TARGET_DATABASE_URL` environment variable, or prompted with `getpass`. It never comes from the command line (option abbreviations are off, so `--target <url>` is rejected), and it is never printed; errors are scrubbed of it. The command:
1. **Refuses** unless:
   - both databases are at the same Alembic revision;
   - every app table in the target is empty, ignoring `auth_sessions` and the `auth_*` keys in `app_settings` (both written by signing in);
   - the source has no table unknown to the models (its data would be left behind);
   - no app table has an integer primary key. All keys are generated strings today, so no sequence needs resetting after the copy; a future integer key makes the command refuse until it handles its sequence.
2. **Checks every value** against the column it goes to, as the target database itself defines it (reflected), falling back to the model:
   - `String(n)` length;
   - NUL characters in text;
   - integer range.

   It lists every problem and stops before writing anything.
3. **Copies in one transaction,** in `Base.metadata.sorted_tables` order (parents before children). It skips `alembic_version`, `auth_sessions` and `auth_*` settings.
4. **Compares row counts** per table and prints the table.

Problems and errors name the table, column and row id, never a value: the data is private.

Tests run it SQLite to SQLite for the logic, with a stubbed column check for the PostgreSQL limits. The rehearsal (task 3) runs it against a real PostgreSQL 18.

*Alternatives:*
- **pgloader.** One more tool to install, and it doesn't know which tables to skip or the app's column limits.
- **A fresh YNAB sync on the server.** It would lose the import batches, receipts, rules and model history (owner's decision).

### D7. Running the copy against the server
1. **Order:** the laptop database is brought to the latest schema (`alembic upgrade head`), and the first deployment creates the same schema on the server. The owner stops the app in Coolify, the copy runs, the models are copied, the app starts again.
2. **Connection:** the copy runs on the laptop through an SSH tunnel to the server's loopback port 5432, as the `ynab` role.
3. **Password:** it comes from a mode-600 file that the owner fills in. The command reads it from there, and the file is deleted afterwards (the same pattern as `scripts/verify/ci-path.sh`).
4. **Models:** `backend/models` is copied into the `ynab-models` volume before the app starts: `tar` over SSH into a one-off container of the app image that mounts the volume, unpacks the files as they are (any version directories and `ACTIVE` included; today only the `legacy` files) and gives them to the app user. Started without them, the app would retrain the active version from history.
5. **First receipt fetch on the server** (task 7.4): the server's Bridge numbers messages afresh, so both folders got a new UIDVALIDITY. Each cursor started over and rescanned the last 60 days: 1,959 messages, of which 1,539 were already stored (matched by content hash; their sources moved to the new numbers by Message-ID), and 420 new, all dated from 12 December, the last fetch on the laptop (56 receipts, 364 not receipts). No Message-ID ended up under two receipts. Older sources keep the laptop's numbers; reading one again finds it by Message-ID.
6. **Prediction and training on the server** (task 7.5, 2026-12-27):
   - Twenty recent import rows predicted in the app container gave the same payee and category as at import, 20 of 20, from the `legacy` model, in 7.6 s. Loading the models took about 515 MB in that process.
   - One training from Settings ran about 3.5 minutes on the CX33. The container peaked at 308 MiB, the host kept more than 5.5 GB available, and swap stayed unused.
   - The candidate was rejected on held-out examples (payee 57.8% against 71.1% for `legacy`), like every training before it. So 7.5 checks that the comparison decides, not that the version becomes active.
   - The page stopped waiting after its 120 s limit and reported a lost connection while the server finished. The limit is now 10 minutes. Long requests pass through Traefik: the first receipt fetch took about 4 minutes.

### D8. CI workflow
`.github/workflows/deploy.yml` runs on every push, to any branch, and on manual dispatch. Only `main` gets past the tests: other branches run the `test` job alone. Runs are grouped per branch. On `main` they queue, so deployments never overlap; on other branches a newer push cancels the older run.

- **Job `test`:**
  - backend: `pip install -r requirements.txt`, then `pytest tests/ -v` (as in AGENTS.md);
  - frontend: `pnpm run lint`, `pnpm run test:flow` and `pnpm run build`.
- **Job `release`** (needs `test`, only on `main`; permissions `contents: read`, `packages: write`):
  - builds and pushes `ghcr.io/cm0s/ynab-flow:<sha>`, with the build argument `APP_REVISION=<sha>` and the label `org.opencontainers.image.revision`;
  - points `:production` at it with `--prefer-index=false`.
- **Job `deploy`** (needs `release`, and runs only when the variable `COOLIFY_APP_UUID` is set):
  - joins the tailnet as an ephemeral `tag:ci` node;
  - calls `POST $COOLIFY_API/deploy?uuid=…` with the deploy-only token;
  - polls `https://ynab.eforney.com/api/health` until `revision` equals the SHA, failing after 10 minutes.

Images are therefore published from the first merge, before the server is set up, and deployment starts once the variable exists. The runbook's CI sketch is replaced by a link to this workflow.

Group 8 results (2026-12-29):
- **8.1, credentials:** the Coolify token "ynab CI deploy" has the `deploy` ability only, is limited to `ynab / production / ynab`, and expires 2027-12-29. The secrets `COOLIFY_DEPLOY_TOKEN`, `TS_OAUTH_CLIENT_ID` and `TS_OAUTH_SECRET` were added from the clipboard by the owner, and the variables `COOLIFY_API` (`http://100.78.249.28:8000/api/v1`) and `COOLIFY_APP_UUID` by me.
- **8.2, first CI deploy:** a manual dispatch on `main` passed all three jobs. CI joined the tailnet as an ephemeral `tag:ci` node, and `/api/health` reported `915cb81`. The running image digest equalled `:production`'s.
- **8.3, rollback drill:** `docker buildx imagetools create --prefer-index=false` pointed `:production` at the previous release `ee02656`, without a rebuild. A Coolify redeploy then served `ee02656`, with the running digest equal to that release's.
  - A second dispatch released `915cb81` again, and health reported it. Its digest changed (`0b204e28…` → `f585d10e…`) because the release job rebuilds, and builds are not byte-identical; `:<sha>` now names the rebuilt image.
  - The tag was moved from the laptop with the owner's `gh` token (`write:packages`), through a temporary Docker config that was deleted afterwards.

### D9. Real client address
Uvicorn's `--proxy-headers`, with `FORWARDED_ALLOW_IPS` set in Coolify to the `coolify` Docker network's subnets, read on the server in task 6.1: `10.0.1.0/24`, and `fd52:d31c:94f5::/64` for IPv6. Only containers on that network, in practice Traefik, can set `X-Forwarded-For`. The container port is not published on the host, so nothing else can reach the app directly.

*Alternative:* **`FORWARDED_ALLOW_IPS='*'`.** It would accept a forged header from any peer that reaches the container. The subnet is just as easy to set.

### D10. Retiring the old hosting
- **In the code, first pull request:** delete `render.yaml`, `.github/workflows/deploy-frontend.yml` and `frontend/.env.production`.
- **On the consoles, only after the hosted app is verified,** done by the owner:
  - delete the Render service;
  - unpublish GitHub Pages;
  - optionally download a final Supabase backup, then delete the Supabase project;
  - delete the repository secrets that only those used.

### D11. Two pull requests for one change
1. **First pull request: code.**
   - the entry point, the image, the copy command and the Bridge image;
   - both workflows;
   - removal of the old hosting files.

   It is merged before the server work, so CI publishes the images Coolify pulls.
2. **Second pull request: after the cutover.**
   - docs that describe the live setup;
   - the tasks checked off;
   - the archive.

regalek-infra gets its own pull request for the inventory and the runbook.

## Risks / Trade-offs

- **[Bridge holds both accounts' Proton sessions on the server.]** A root compromise of `regalek` would expose both mailboxes, and the vault and its key are also in the Hetzner backups.
  → SMTP is never forwarded, and IMAP is reachable only on the private network. If the server is ever compromised, the runbook says to revoke Bridge's sessions in both Proton accounts. The owner accepted this when choosing Bridge on the server.
- **[Proton stops accepting an old Bridge version.]** Receipt fetching then fails with a status message.
  → The version is pinned in `deploy/bridge/`. To update, change the tag and commit, let `bridge-image.yml` build, then redeploy the resource. The sign-in survives in the volume. The procedure goes in the inventory notes.
- **[Bridge's local cache grows with the mailboxes.]** Bridge v3 stores message data for every synced account.
  → Check the volume size after the first sync (task 6.4). The disk is 80 GB, and Coolify warns at 80% use.
  → Task 6.4, after the first sync of both accounts (finished 2026-12-23 17:03 UTC): the volume holds 14 GB, nearly all of it Bridge's message store (`gluon`), and the server disk is at 24 of 75 GB (33%). Bridge's own logs stay small: it starts a new file at 5 MB and, at each new file, deletes old ones to keep all logs near 200 MB, the running session included (`internal/logging/pruning.go` in v3.27.3); they were at 49 MB.
- **[PostgreSQL behaves differently from SQLite]** (string limits, case-sensitive comparisons, ordering).
  → The copy's checks catch the stored values. The rehearsal (task 3) runs the real image against PostgreSQL 18 with the copied data and goes through the main screens before the server is touched.
- **[Memory: model training, Bridge and PostgreSQL on 8 GB.]**
  → Watch `docker stats` during the first training on the server (task 7.5). Swap is 2 GB.
- **[The laptop and the server drift apart after the copy.]** Work done locally after the copy would be lost.
  → The copy happens at the cutover, and the README then calls the local database a sandbox.
- **[Partner's account.]** Signing it in to Bridge needs the partner's password and 2FA.
  → Planned as an owner step. Until then, the hosted app fetches only the `me` mailbox, and the status names the missing one.
- **[The first deploy fails on a configuration mistake]** (hash mangled, wrong `DATABASE_URL`).
  → The startup checks name the variable, and Coolify reports the failed deployment on Telegram. The first deployment is started from the dashboard and watched.

## Migration Plan

1. **Rehearsal on the laptop:** PostgreSQL 18 container, the copy, the real image, smoke checks.
2. **First pull request** (code): merge. `deploy.yml` publishes `ghcr.io/cm0s/ynab-flow:<sha>` and `:production`, and `bridge-image.yml` publishes the Bridge image. The deploy job is skipped, because `COOLIFY_APP_UUID` is not set yet.
3. **Server setup:**
   - Coolify project `ynab`;
   - database and role (owner's password steps);
   - Bridge resource, then the `init` sign-in for both accounts;
   - app resource with its environment, volume and certificate file;
   - the first deployment from the dashboard.
4. **Cutover:**
   - stop the app, copy the data and the models, start the app;
   - sign in, check counts and screens, fetch receipts;
   - add `ynab` to the nightly backups and check one dump.
5. **CI deploys:** the owner creates the deploy token, the GitHub secrets and the variables. Then a manual dispatch, or the second pull request's merge, proves the full CI path, and a rollback drill points `:production` at the previous SHA.
6. **Retire** the old Render, Pages and Supabase resources (owner). Then the regalek-infra pull request, the second ynab-flow pull request, and the archive.

**Rollback:**
- **Before the cutover,** nothing changes for the laptop setup.
- **After it,** the laptop database is still there, untouched by the copy. Returning to local use means taking a dump of the `ynab` database, which has to be copied back by hand. Not expected.
- **A bad deployment** is rolled back by pointing `:production` at the previous SHA and deploying again.

## Open Questions

- **Bridge release tag.** Answered in task 4.1: `v3.27.3` (released 2026-12-18), commit `4bc8b5de314532a03d5a02fedbed919adb8740eb`. It builds with `golang:1.26.7-trixie` (go.mod's toolchain) and runs on `debian:trixie-slim`. Findings from the build:
  - Bridge v3 keeps its TLS certificate in its vault, not in a `cert.pem` file. The entrypoint's `cert` mode exports it with the CLI (`cert export`) into a temporary directory and prints only `cert.pem`.
  - The image runs the `bridge` binary itself, not the `proton-bridge` launcher, so a downloaded update is never started. `init` also turns automatic updates and usage diagnostics off.
  - `init` and `cert` start their own Bridge, so the running one is stopped first.
