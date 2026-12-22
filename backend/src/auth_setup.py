"""Generate the sign-in settings for the server: ``python -m src.auth_setup`` (run from ``backend/``).

Asks for a username and a password, creates a new TOTP secret for an authenticator app, checks one code from
it, then prints ADMIN_USERNAME, ADMIN_PASSWORD_HASH and ADMIN_TOTP_SECRET. Nothing is written to disk and the
plain password is never printed. Running it again and setting the new values signs out every session.
"""
import getpass
import re
import sys
import time

import pyotp
from argon2 import PasswordHasher

ISSUER = "YNAB Flow"
PASSWORD_TRIES = 3
_USERNAME = re.compile(r"^[A-Za-z0-9._@-]{1,64}$")


def _now() -> float:
    """The current time; tests freeze it."""
    return time.time()


def _ask_password():
    for _ in range(PASSWORD_TRIES):
        first = getpass.getpass("Password: ")
        if not first:
            print("The password cannot be empty.")
            continue
        if getpass.getpass("Repeat the password: ") == first:
            return first
        print("The passwords do not match. Try again.")
    return None


def _code_is_valid(totp: pyotp.TOTP, code: str) -> bool:
    step = int(_now() // totp.interval)
    code = re.sub(r"\s", "", code)
    return any(code == totp.generate_otp(step + offset) for offset in (-1, 0, 1))


def main() -> int:
    username = input("Username [admin]: ").strip() or "admin"
    if not _USERNAME.match(username):
        print("Use 1 to 64 letters, digits or . _ @ - for the username. No values printed.")
        return 1
    password = _ask_password()
    if password is None:
        print("The password was not confirmed. No values printed.")
        return 1

    secret = pyotp.random_base32(32)
    totp = pyotp.TOTP(secret)
    print()
    print("Add this account to your authenticator app (for example Proton Pass), with the secret or the link:")
    print(f"  Secret:     {secret}")
    print(f"  Setup link: {totp.provisioning_uri(name=username, issuer_name=ISSUER)}")
    print()
    if not _code_is_valid(totp, input("Code shown by the authenticator: ")):
        print("That code is not valid, so no values were printed. Check the clock of this computer and the "
              "authenticator entry, then run the helper again (it creates a new secret each time).")
        return 1

    password_hash = PasswordHasher().hash(password)
    print()
    print("The code works. Set these three values in the server configuration, keeping the single quotes in")
    print(".env files. In Coolify, mark ADMIN_PASSWORD_HASH as literal so its $ characters are kept.")
    print()
    print(f"ADMIN_USERNAME='{username}'")
    print(f"ADMIN_PASSWORD_HASH='{password_hash}'")
    print(f"ADMIN_TOTP_SECRET='{secret}'")
    print()
    print("Save the password and the secret (or the setup link) in your password manager. Setting new values")
    print("signs out every session.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. No values printed.")
        sys.exit(1)
