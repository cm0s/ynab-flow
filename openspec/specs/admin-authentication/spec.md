# admin-authentication Specification

## Purpose

Lets exactly one person, the owner, use the app when it is reachable from the internet: sign-in with a password and a one-time code, sessions held by the server, and protection of every API route, without any third-party identity service.

## Requirements

### Requirement: Sign in with username, password and one-time code
When authentication is enabled, the app SHALL accept a sign-in only if the username, the password and a current 6-digit time-based one-time code (TOTP, 30-second steps, compatible with standard authenticator apps) are all correct. A code from the step before or after the current one SHALL also be accepted, to allow for clock drift. A failed sign-in SHALL return the same error whichever part was wrong.

#### Scenario: Successful sign-in
- **WHEN** the owner submits the configured username, the correct password and the code currently shown by the authenticator
- **THEN** a session is created and the app opens

#### Scenario: Wrong password
- **WHEN** the owner submits the correct username and code but a wrong password
- **THEN** sign-in is refused with "Invalid username, password or code" and no session is created

#### Scenario: Wrong code
- **WHEN** the username and password are correct but the code is wrong or older than one step
- **THEN** sign-in is refused with the same message as for a wrong password

#### Scenario: Slightly late code
- **WHEN** the owner submits the code of the previous 30-second step together with the correct username and password
- **THEN** sign-in succeeds

### Requirement: Each one-time code works once
A one-time code SHALL be accepted for at most one sign-in. Once a code has been accepted, that code and the codes of earlier steps SHALL be refused, also after a restart of the app.

#### Scenario: Replayed code
- **WHEN** a sign-in succeeds and the same username, password and code are submitted again within the same 30 seconds
- **THEN** the second sign-in is refused

### Requirement: Credentials come only from the server configuration
The username, the password hash and the TOTP secret SHALL be read only from the server's configuration. The app SHALL NOT offer sign-up, first-run setup, password change or code reset. The password SHALL never be stored in plain text, only as a salted, deliberately slow hash.

#### Scenario: No way to set credentials through the app
- **WHEN** anyone calls the API or opens the app without a session
- **THEN** no route or page allows creating an account or changing the username, password or TOTP secret

#### Scenario: Plain password never stored
- **WHEN** the configuration and the database are inspected
- **THEN** the password appears only as its hash

### Requirement: Credential helper
A command-line helper SHALL generate the three configuration values. It asks for the username and the password (entered twice, without echo), creates a new random TOTP secret, and shows it as text and as an authenticator setup link. It SHALL ask for a current code and accept the values only if that code is valid. It SHALL print the values for the owner to copy and SHALL NOT write the plain password anywhere.

#### Scenario: Set up a new authenticator
- **WHEN** the owner runs the helper, enters a password twice, adds the shown secret to the authenticator and types the code it displays
- **THEN** the helper prints the username, password hash and TOTP secret ready to paste into the server configuration

#### Scenario: Authenticator not set up correctly
- **WHEN** the code typed into the helper is wrong
- **THEN** the helper says so and prints no configuration values

#### Scenario: Passwords do not match
- **WHEN** the two password entries differ
- **THEN** the helper asks again and prints nothing

### Requirement: Refuse to start with broken credentials
When authentication is required, the app SHALL refuse to start if the username, password hash or TOTP secret is missing or malformed. The startup error SHALL name the missing or malformed setting without showing its value.

#### Scenario: Missing TOTP secret
- **WHEN** the app starts with authentication required, a username and a password hash, but no TOTP secret
- **THEN** startup fails with an error naming the TOTP secret setting

#### Scenario: Mangled password hash
- **WHEN** the password hash setting is not a valid hash, for example because the hosting tool changed characters in it
- **THEN** startup fails with an error naming the password hash setting

### Requirement: Session held by the server in a protected cookie
A successful sign-in SHALL create a session stored by the server and identified by a long random value. That value SHALL be sent only as a cookie that page scripts cannot read, that is sent only over HTTPS and only on same-site requests, and that is valid for the whole app. The session value SHALL never appear in a response body, a URL or the logs.

#### Scenario: Cookie set on sign-in
- **WHEN** a sign-in succeeds over HTTPS
- **THEN** the response sets a session cookie marked HttpOnly, Secure and SameSite=Strict, with path `/`, and the response body contains no token

#### Scenario: Stolen database row is not a session
- **WHEN** someone reads the stored sessions from the database
- **THEN** they cannot rebuild a valid cookie from what is stored

### Requirement: Session lifetime
A session SHALL end after 7 days without use, and in any case 30 days after sign-in. An expired session SHALL be treated like no session.

#### Scenario: Idle session
- **WHEN** a session has not been used for more than 7 days
- **THEN** the next request with it is answered with 401 and the owner must sign in again

#### Scenario: Maximum lifetime
- **WHEN** a session is used regularly but was created more than 30 days ago
- **THEN** the next request with it is answered with 401

### Requirement: Sign-out ends the session
Signing out SHALL delete the session on the server and clear the cookie in the browser, so the old cookie value no longer works anywhere.

#### Scenario: Sign out
- **WHEN** the owner clicks "Sign out"
- **THEN** the sign-in form is shown, and a request replaying the old cookie value is answered with 401

### Requirement: Changing the credentials ends all sessions
When the configured username, password hash or TOTP secret changes, every session created before the change SHALL stop working.

#### Scenario: Password rotated
- **WHEN** the owner configures a new password hash and the app restarts
- **THEN** every existing session is answered with 401 and only a sign-in with the new password works

### Requirement: Every API route requires a session
When authentication is enabled, every API route except the health check, the sign-in route and the hidden API documentation SHALL answer 401 without a valid session, without doing any work.

#### Scenario: Request without a session
- **WHEN** a request without a session cookie, or with an unknown or expired one, calls any data route such as the plans list or the CSV upload
- **THEN** the response is 401 and nothing is read or changed

#### Scenario: Health check stays open
- **WHEN** the health check is called without a session
- **THEN** it answers normally

#### Scenario: Session status
- **WHEN** the app asks whether it is signed in
- **THEN** the answer says whether the current request has a valid session and whether authentication is enabled at all, and reveals nothing else

### Requirement: API documentation hidden when authentication is enabled
When authentication is enabled, the interactive API documentation and the machine-readable API description SHALL answer 404, with or without a session, as if they did not exist. When authentication is disabled, they SHALL stay available.

#### Scenario: Documentation on the public app
- **WHEN** anyone, signed in or not, opens the API documentation or the API description while authentication is enabled
- **THEN** the response is 404 and no route is listed

#### Scenario: Documentation in local development
- **WHEN** the backend runs without authentication
- **THEN** the API documentation and the API description are served as before

### Requirement: Limit failed sign-ins per client
After 5 failed sign-ins from one client address within 15 minutes, further sign-in attempts from that address SHALL be refused with 429 until those 15 minutes have passed, whether or not the credentials are correct.

#### Scenario: Too many failures from one address
- **WHEN** one address fails to sign in 5 times within 15 minutes and then submits correct credentials
- **THEN** the attempt is refused with "Too many attempts, try again later"

#### Scenario: Other addresses unaffected
- **WHEN** one address is being refused and the owner signs in correctly from another address
- **THEN** the owner's sign-in succeeds

### Requirement: Suspend sign-in after repeated wrong codes
A correct password with a wrong code means the password may be known to someone else. After 5 such attempts within one hour, from any addresses, all sign-ins SHALL be refused with 429 for one hour, also across restarts. Each such attempt SHALL be logged as a warning, without any credential.

#### Scenario: Password known, codes guessed
- **WHEN** 5 sign-ins within one hour use the correct username and password with wrong codes
- **THEN** every sign-in, including a fully correct one, is refused for the next hour and the log shows a warning for each attempt

### Requirement: Reject cross-origin changes
When authentication is enabled, a request that can change data (any method other than GET, HEAD and OPTIONS) SHALL be refused with 403 unless its origin is one of the configured allowed origins. This applies to sign-in and sign-out as well.

#### Scenario: Form posted from another site
- **WHEN** a page on another site makes the owner's browser send a POST to the app
- **THEN** the request is refused with 403 and nothing changes

#### Scenario: Same origin
- **WHEN** the app's own page sends a POST from an allowed origin with a valid session
- **THEN** the request is processed normally

### Requirement: Sign-in form and expired sessions in the app
The app SHALL show a sign-in form with username, password and code fields when there is no valid session. Whenever the API answers 401, the app SHALL discard cached data and show the sign-in form again.

#### Scenario: Open the app signed out
- **WHEN** the owner opens the app without a valid session
- **THEN** the sign-in form is shown and no data is loaded

#### Scenario: Session expires while working
- **WHEN** the session expires and the app's next request gets 401
- **THEN** the sign-in form replaces the app and no previously loaded data stays visible

### Requirement: Local development without authentication
When no credentials are configured and authentication is not required, the API SHALL stay open as before, the app SHALL open without a sign-in form, and the session status SHALL report authentication as disabled. Configuring the credentials SHALL turn authentication on.

#### Scenario: Local development
- **WHEN** the backend runs with no credentials and without the "authentication required" setting
- **THEN** every route works without a session and the app shows no sign-in form or sign-out button

#### Scenario: Credentials configured locally
- **WHEN** the backend runs with all three credentials set but without the "authentication required" setting
- **THEN** authentication is enabled exactly as in production
