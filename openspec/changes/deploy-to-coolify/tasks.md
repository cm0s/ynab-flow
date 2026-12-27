# Tasks

## 1. One origin for the app and the API

- [x] 1.1 Add `backend/src/server.py` (design D1): an ASGI app that sends `/api` and `/api/...` HTTP requests to `src.main:app` with `/api` moved to `root_path`, sends `lifespan` events to it, and serves the built frontend for every other path, with `index.html` for paths that match no file. Verify with new tests in `tests/test_server.py`, using a temporary static directory:
  - `/api/health` reaches the API;
  - `/` and `/some/page` return `index.html`;
  - an existing asset is served as itself;
  - the FastAPI startup handlers run when the server's lifespan starts;
  - a session cookie set through `/api/auth/login` works on a following `/api/...` request.
- [x] 1.2 Make `/health` return `{"status": "ok", "revision": <APP_REVISION or "dev">}` (spec "Health check reports the running revision"). Verify with a test, with and without `APP_REVISION`, and check that `/health` is still the only open data route in the route walk of `tests/test_auth.py`.
- [x] 1.3 In `frontend/vite.config.ts`, stop requiring `VITE_API_URL` in production builds. Verify:
  - `pnpm run build` with no `VITE_*` variables succeeds;
  - `grep -o '"/api"' dist/assets/*.js` finds the default;
  - `pnpm run lint` is clean.

## 2. Container image

- [x] 2.1 Add the multi-stage `Dockerfile` and `.dockerignore` (design D2). The final stage runs as a non-root user, has `curl`, and runs `alembic upgrade head && uvicorn src.server:app --host 0.0.0.0 --port 8000 --proxy-headers`. Verify:
  - `docker build --build-arg APP_REVISION=local-test -t ynab-flow:local .` succeeds;
  - `docker run --rm ynab-flow:local sh -c 'id -u; ls /app /app/static'` shows a non-zero user and the frontend files;
  - `find / -name '.env' -o -name '*.db'` inside the image finds no app files.
- [x] 2.2 Check the image's start-up rules with a throwaway SQLite file in a temporary volume:
  - with `AUTH_REQUIRED=true` and no `ADMIN_*` values, the container exits with an error naming `ADMIN_USERNAME` (spec "Sign-in always required when hosted");
  - with throwaway credentials, `/api/health` reports `local-test`, `/` serves the frontend, and `/api/docs` answers 404.
- [x] 2.3 Check the proxy headers (design D9) on the running container with a deliberate wrong sign-in carrying `X-Forwarded-For: 203.0.113.9`:
  - with the default `FORWARDED_ALLOW_IPS`, the warning logs the Docker gateway address;
  - with `FORWARDED_ALLOW_IPS` set to that gateway, it logs `203.0.113.9`.
- [x] 2.4 Update `AGENTS.md` (Deployment) and `README.md` (Hosting): one image, `src.server:app` with `/api`, `APP_REVISION` in `/health`, `FORWARDED_ALLOW_IPS`, single worker, and how to build and run the image locally. Verify that the documented local build and run commands work as written.

## 3. Copying the local database

- [x] 3.1 Add `backend/src/tools/copy_database.py` (`python -m src.tools.copy_database`, design D6):
  - target from `--target-file` (mode 600), `TARGET_DATABASE_URL` or `getpass`, never from the command line;
  - refuses on different revisions, a non-empty target, an unknown source table or an integer primary key;
  - checks every value against the target's own columns (string length, NUL characters, integer range) and lists all problems before writing anything;
  - copies in one transaction in `sorted_tables` order, skipping `alembic_version`, `auth_sessions` and `auth_*` settings;
  - prints per-table counts and fails if any count differs.

  Verify with tests in `tests/test_copy_database.py` (SQLite to SQLite):
  - a full copy matches the counts;
  - a non-empty target, a revision mismatch, an unknown table and a NUL character each refuse, and the target stays unchanged;
  - sessions and `auth_*` settings are not copied;
  - the target URL with its password never appears in the output, and `--target <url>` is rejected.
- [x] 3.2 Rehearse on the laptop:
  - copy `backend/ynab_flow.db` to the scratch directory;
  - start a throwaway `postgres:18` container and create the schema with `alembic upgrade head`;
  - run the copy and check that the counts match;
  - run `ynab-flow:local` against it with throwaway credentials and a copy of `backend/models`;
  - in Chrome, sign in and open the plans, the import batches, the receipts list and the spending views;
  - create a rule and check that its id is above the copied maximum.

  Then remove the container, its volume, the copies and the throwaway credentials. Fix any PostgreSQL difference found, with a test.
- [x] 3.3 Document the copy in `README.md` ("Moving the local data to the server"):
  - the SSH tunnel;
  - the mode-600 file holding `TARGET_DATABASE_URL`, filled in by the owner;
  - the command, then `shred -u` on the file.

  Verify that the command lines match the tool's options.

## 4. Proton Mail Bridge image

- [x] 4.1 Add `deploy/bridge/Dockerfile` and its entrypoint (design D4):
  - build stage at the newest stable `ProtonMail/proton-bridge` v3 release tag, with the expected commit recorded and checked;
  - `make build-nogui`;
  - Debian slim runtime with `pass`, `gnupg`, `socat` and `ca-certificates`, as user `bridge`;
  - `init` mode (GPG key, `pass init`, `bridge --cli`) and default mode (`bridge --noninteractive` and the IMAP forwarder on 11143).

  Record the tag in the design's Open Questions answer. Verify:
  - `docker build deploy/bridge` succeeds;
  - `bridge --version` in the image prints the pinned version;
  - in default mode, from a second container on the same Docker network, port 11143 accepts a connection and greets with IMAP, while port 1025 is refused.
- [x] 4.2 Write `deploy/bridge/README.md`:
  - the one-time `init` sign-in for the `me` and `partner` accounts;
  - reading the IMAP credentials with `info`;
  - extracting `cert.pem` from the volume;
  - updating the pinned version;
  - revoking Bridge's sessions in both Proton accounts if the server is compromised.

  Verify that every command matches the entrypoint's modes and paths.
- [x] 4.3 Check that the remote Bridge rules hold (spec `receipt-ingestion`, "Bridge on another machine" and "Remote Bridge without a matching certificate"): with a non-loopback host and no certificate, or with a certificate that doesn't match, no `LOGIN` is sent and the status explains why. Verify with tests in `tests/` (add any that are missing), and update the `BRIDGE_*` comments in `backend/.env.example` for a Bridge on the server.

## 5. CI and the first pull request

- [x] 5.1 Add `.github/workflows/deploy.yml` (design D8): `test` on every push to any branch; `release` and `deploy` only on `main` (`deploy` only when `vars.COOLIFY_APP_UUID` is set). Runs are grouped per branch and queue on `main`. Least permissions, and the health-revision wait capped at 10 minutes. Verify that the YAML parses, that the test commands match AGENTS.md, and that no secret value appears in the file.
- [x] 5.2 Add `.github/workflows/bridge-image.yml`: builds and pushes `ghcr.io/cm0s/proton-bridge:<version>` on changes under `deploy/bridge/**` and on manual dispatch. Verify that the YAML parses and that the tag comes from the pinned version.
- [x] 5.3 Delete `render.yaml`, `.github/workflows/deploy-frontend.yml` and `frontend/.env.production` (design D10). Verify that `grep -rniE "render\.com|onrender|supabase|deploy-pages" --exclude-dir={node_modules,venv,archive,.git} .` finds only the README lines about retiring the old hosting.
- [x] 5.4 Run `pytest tests/ -v`, `pnpm run lint`, `pnpm run test:flow` and `pnpm run build`, then open the first pull request; the branch push runs the `test` job alone. After the owner merges it, verify:
  - on `main`, the `test` and `release` jobs pass and `deploy` is skipped;
  - `bridge-image.yml` publishes the Bridge image;
  - `docker buildx imagetools inspect` shows `ghcr.io/cm0s/ynab-flow:production` at the merge commit's digest;
  - `ssh regalek docker pull` works for both images.

## 6. Server setup

- [x] 6.1 Read the `coolify` network's subnet (`docker network inspect coolify`). Create project `ynab` and the `proton-bridge` resource (design D3), redeploy it once, and record which hostname stays reachable from another container across the redeploy, or set the fallback network alias. Verify by connecting to `<hostname>:11143` from a throwaway container on the `coolify` network before and after the redeploy. Record both values in design D3 and D9.
- [x] 6.2 Owner: create the `ynab` database and role with the regalek-infra runbook (step 5); the password stays in the password manager. Verify the script's last line (`f`, `f`, `f`, owner `ynab`, `{ynab=CTc/ynab}`) and the login check.
- [x] 6.3 Owner, with the steps in `deploy/bridge/README.md`:
  - stop the Bridge resource and run `init` with the `ynab-bridge` volume;
  - sign in to `me` and `partner`, and save each account's IMAP user name and Bridge password in the password manager;
  - start the resource.

  Verify that the container runs, that its log shows both accounts connected, and that port 11143 answers from the `coolify` network.
- [x] 6.4 After Bridge's first sync, record the `ynab-bridge` volume size and the server's disk use. Verify that disk use stays below 70%.
- [x] 6.5 Create the `ynab` app resource (design D3): image, port, domain, health check `/api/health`, volume `ynab-models` at `/app/models`, and the file mount with Bridge's `cert.pem`. I add the plain settings; the owner adds the secret values. Start the first deployment from the dashboard. Verify:
  - `/api/health` reports the `main` commit;
  - the runbook's step 9 HTTPS checks pass (HTTP/2, redirect, Let's Encrypt, running digest equals `:production`);
  - `/api/docs` answers 404;
  - the sign-in form shows.

## 7. Cutover

- [x] 7.1 Stop the app. Open the SSH tunnel. The owner fills the mode-600 file. Run the copy (design D7). Verify that every table's count matches the local database, then `shred -u` the file and close the tunnel.
- [x] 7.2 Copy `backend/models` into the `ynab-models` volume. Verify with `ls` in the started container that the files match the local folder (today: the `legacy` version's `payee_model.joblib` and `category_model.joblib`, with no `ACTIVE` file; the rejected versions keep no files). Verify also that the app reports the same active model version as locally, and that its log shows no retraining at startup.
- [x] 7.3 Start the app. The owner signs in, then once enters a wrong code on purpose. Verify:
  - the transaction, receipt and import-batch counts shown match the local app;
  - the spending views open;
  - the warning in the log shows the owner's public address, not Traefik's.
- [x] 7.4 The owner fetches receipts in the hosted app. Verify:
  - both mailboxes are read and the status reports Bridge's certificate as verified;
  - only messages not already stored are added: the receipt count rises by at most the number of new receipt mails.
- [x] 7.5 Predict a classification on an import row, then start one model training on the server while watching `docker stats`. Verify that the predictions work, that training completes and the held-out comparison decides (the candidate is promoted, or rejected with its scores), and record peak memory in the inventory notes.
- [x] 7.6 In Coolify, add `ynab` to the nightly backup list and remove the `postgres` placeholder, then **Back Up Now**. Verify with the runbook's `pg_restore -l` check that the dump lists the app's tables.
- [x] 7.7 In `README.md`, say that the hosted app holds the real data and that the local database is now a sandbox. Verify by reading the section.

## 8. Deployments from CI

- [ ] 8.1 Owner: create the deploy token (Deploy only, scoped to `ynab / production / ynab`, 1 year) and add the GitHub secrets `COOLIFY_DEPLOY_TOKEN`, `TS_OAUTH_CLIENT_ID` and `TS_OAUTH_SECRET`. I add the variables `COOLIFY_API` and `COOLIFY_APP_UUID`. Verify the names with `gh secret list` and `gh variable list`.
- [ ] 8.2 Run `deploy.yml` on `main` by manual dispatch. Verify that all three jobs pass, that `/api/health` reports the run's commit, and that the running container's image digest equals `:production`'s.
- [ ] 8.3 Rollback drill (spec "Roll back without rebuilding"): point `:production` at the previous release's SHA, deploy, and check that `/api/health` reports it. Then release the current SHA again and check that it reports that one.

## 9. Retiring the old hosting

- [ ] 9.1 Owner: delete the Render service `ynab-flow`. Verify that `https://ynab-flow.onrender.com/health` no longer answers from the app.
- [ ] 9.2 Unpublish GitHub Pages for the repository, with the owner's approval. Verify that `https://cm0s.github.io/ynab-flow/` returns 404.
- [ ] 9.3 Owner: optionally download a final backup from the Supabase dashboard, then delete the Supabase project. Delete the repository secrets that only the old hosting used. Verify that `gh secret list` shows only the secrets from 8.1.

## 10. regalek-infra

- [ ] 10.1 In `cm0s/regalek-infra`, on a branch:
  - in `docs/inventory.md`: add the `ynab` and `proton-bridge` rows (image, hostname, database, volumes, backup scope, token expiry), record `ynab` in the nightly backup list, and note the Bridge update and memory findings;
  - in `docs/runbooks/add-an-app.md`: replace the CI sketch with a link to ynab-flow's `deploy.yml`, and add the stable-hostname and proxy-subnet findings from 6.1.

  Open a pull request. Verify that the inventory says no secret values and that the runbook links resolve.

## 11. Final checks

- [ ] 11.1 Update the `receipt-ingestion` Purpose in `openspec/specs/receipt-ingestion/spec.md` so it no longer says "local" Bridge. Run `openspec validate deploy-to-coolify --strict`, `pytest tests/ -v`, `pnpm run lint`, `pnpm run test:flow` and `pnpm run build`. Verify that all pass and that `https://ynab.eforney.com` still reports the latest `main` commit.

## Workflow follow-up

- Open the second ynab-flow pull request (docs after the cutover, task checkboxes), and merge it once reviewed. Its merge deploys through CI.
- Merge the regalek-infra pull request.
- Archive the change and sync `production-hosting` and `receipt-ingestion` into `openspec/specs/`.
