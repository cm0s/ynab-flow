# production-hosting Specification

## Purpose

Runs the app for the owner at `https://ynab.eforney.com` on their own server: one origin for the app and its API, deployments from CI that can be checked and rolled back, data and models that survive redeployments, receipt fetching through a Bridge on the server, and the one-time move of the local data.

## Requirements

### Requirement: App and API on one origin
The hosted app SHALL serve the frontend and the API from the same HTTPS origin: the API under `/api`, the frontend everywhere else. A page path outside `/api` that matches no frontend file SHALL return the frontend's start page; a missing file SHALL answer 404.

#### Scenario: Open the app
- **WHEN** the owner opens `https://ynab.eforney.com/`
- **THEN** the frontend loads, and its API calls go to `https://ynab.eforney.com/api/...` with the session cookie

#### Scenario: API path
- **WHEN** a request is made to `/api/health`
- **THEN** the API answers it, not the frontend

#### Scenario: Unknown page path
- **WHEN** a browser requests a page path outside `/api` that matches no frontend file
- **THEN** the frontend's start page is returned

#### Scenario: Missing file after a deployment
- **WHEN** a browser still holding an old start page requests a frontend file that the new version no longer has
- **THEN** the answer is 404, not the start page

### Requirement: Sign-in always required when hosted
The hosted app SHALL run with authentication required. If the sign-in credentials are missing or malformed, the app SHALL NOT start, rather than start without sign-in.

#### Scenario: Credentials removed by mistake
- **WHEN** the hosted app is deployed without one of the sign-in credentials
- **THEN** the new version does not start, and no API route answers without a session

### Requirement: Real client address behind the proxy
The hosted app SHALL take the client address from the reverse proxy's forwarded headers, and only from the proxy. A forwarded header sent by any other source SHALL be ignored.

#### Scenario: Visitor through the proxy
- **WHEN** a visitor fails to sign in through `https://ynab.eforney.com`
- **THEN** the warning in the log shows the visitor's public address, not the proxy's

#### Scenario: Spoofed header from outside
- **WHEN** a visitor sends their own `X-Forwarded-For` header
- **THEN** the address used for attempt limits is the one the proxy saw, not the one the visitor wrote

### Requirement: Health check reports the running revision
The health check SHALL stay open without a session and SHALL report the source revision (commit) of the running version, and nothing else about the app or its data.

#### Scenario: After a deployment
- **WHEN** the health check is called after a deployment of commit `abc123`
- **THEN** it answers 200 and reports revision `abc123`

### Requirement: Deployments from CI after tests pass
Every push to any branch SHALL run the backend and frontend tests. For a push to `main`, and only if the tests pass, CI SHALL publish an image for that commit, make it the released version and deploy it. The deployment SHALL count as done only when the health check reports that commit.

#### Scenario: Tests fail
- **WHEN** a push to `main` breaks a test
- **THEN** no image is released and the running version is unchanged

#### Scenario: Push to another branch
- **WHEN** a commit is pushed to a branch other than `main`
- **THEN** the tests run on it, and no image is published or deployed

#### Scenario: Successful deployment
- **WHEN** a push to `main` passes the tests
- **THEN** within minutes the health check at `https://ynab.eforney.com/api/health` reports that commit, and the workflow succeeds only then

### Requirement: Roll back without rebuilding
The owner SHALL be able to return to an earlier deployed commit by releasing its existing image again, without rebuilding it.

#### Scenario: Roll back
- **WHEN** the release tag is pointed at an earlier commit's image and a deployment is started
- **THEN** the health check reports the earlier commit

### Requirement: Data and models survive redeployments
The hosted app's data SHALL live in the server's PostgreSQL database, which is included in the nightly backups. The trained models and their versions SHALL be kept on persistent storage outside the container image.

#### Scenario: Redeploy
- **WHEN** a new version is deployed or the container restarts
- **THEN** all data and the active model version are the same as before

#### Scenario: Nightly backup
- **WHEN** the nightly database backup runs
- **THEN** a dump of the app's database is created

### Requirement: Copy the local database to the hosted database
A command SHALL copy every table of a local SQLite database into an empty PostgreSQL database with the same schema version, except sign-in sessions and sign-in state. It SHALL check every value before writing, write nothing if any value would be rejected, and confirm afterwards that the row counts match.

#### Scenario: Successful copy
- **WHEN** the owner runs the copy from the local database into the new hosted database
- **THEN** every table except sign-in sessions has the same number of rows in both, and new rows created afterwards get fresh identifiers

#### Scenario: Value PostgreSQL would reject
- **WHEN** a local value is longer than its column allows or contains a character PostgreSQL cannot store
- **THEN** the command lists each such table, column and row, and writes nothing

#### Scenario: Target not empty
- **WHEN** the target database already holds app data
- **THEN** the command refuses to run and changes nothing

#### Scenario: Schema versions differ
- **WHEN** the local and the target database are at different migration versions
- **THEN** the command refuses to run and names both versions

#### Scenario: Password kept out of sight
- **WHEN** the copy runs
- **THEN** the target database password does not appear in the command line, the output or the logs

### Requirement: Mail Bridge on the server
Proton Mail Bridge SHALL run on the server in its own container, built from Proton's official source at a pinned version. Its IMAP service SHALL be reachable only on the server's private container network, and its SMTP service SHALL NOT be reachable from outside its container. Its sign-in SHALL survive restarts and redeployments.

#### Scenario: Fetch receipts from the hosted app
- **WHEN** the owner fetches receipts in the hosted app while the laptop is off
- **THEN** both household mailboxes are read through the server's Bridge

#### Scenario: Bridge restarted
- **WHEN** the Bridge container restarts or is redeployed
- **THEN** it comes back signed in to both accounts without the owner signing in again

#### Scenario: Reach from the internet
- **WHEN** someone on the internet tries to connect to Bridge's IMAP or SMTP ports on the server's public addresses
- **THEN** no connection is established

### Requirement: Only the owner's hosting remains
Once the hosted app works, the earlier hosting SHALL be gone. That means no Render service, no GitHub Pages site and no Supabase project, and no configuration or secrets for them in the repository.

#### Scenario: Repository after the move
- **WHEN** the repository is searched for Render, GitHub Pages or Supabase configuration
- **THEN** no configuration, workflow or environment file for them is found, only notes that they were retired
