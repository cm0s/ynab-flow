"""The credential helper (python -m src.auth_setup), driven with scripted prompts and a frozen clock."""
import re

import pyotp
import pytest

from src import auth, auth_setup
from tests.test_auth import T0, api, clock, database, sign_in  # noqa: F401  (shared sign-in fixtures)

SECRET = "KRUGS4ZANFZSAYJAORSXG5BAONSWG4TFOQ"
PASSWORD = "a long and unusual passphrase"
CURRENT_CODE = pyotp.TOTP(SECRET).generate_otp(int(T0 // 30))
WRONG_CODE = next(c for c in ("000000", "111111") if c not in
                  {pyotp.TOTP(SECRET).generate_otp(int(T0 // 30) + offset) for offset in (-1, 0, 1)})


@pytest.fixture()
def helper(monkeypatch, capsys):
    """Runs the helper with scripted answers at time T0; returns (exit status, printed text)."""
    monkeypatch.setattr(auth_setup.pyotp, "random_base32", lambda length=32: SECRET)
    monkeypatch.setattr(auth_setup, "_now", lambda: T0)

    def run(username="admin", passwords=(PASSWORD, PASSWORD), code=CURRENT_CODE):
        answers, typed = iter([username, code]), iter(passwords)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
        monkeypatch.setattr(auth_setup.getpass, "getpass", lambda prompt="": next(typed))
        status = auth_setup.main()
        return status, capsys.readouterr().out

    return run


def printed_values(output):
    return dict(re.findall(r"^(ADMIN_[A-Z_]+)='([^']*)'$", output, re.M))


def test_printed_values_pass_the_startup_check_and_sign_in(helper, api, clock):  # noqa: F811
    status, output = helper()
    assert status == 0
    values = printed_values(output)
    assert set(values) == {"ADMIN_USERNAME", "ADMIN_PASSWORD_HASH", "ADMIN_TOTP_SECRET"}
    assert values["ADMIN_USERNAME"] == "admin" and values["ADMIN_TOTP_SECRET"] == SECRET
    assert f"otpauth://totp/YNAB%20Flow:admin?secret={SECRET}&issuer=YNAB%20Flow" in output
    assert PASSWORD not in output
    auth.configure(values)                     # what startup does; raises if a value is malformed
    assert sign_in(api(), password=PASSWORD, code=CURRENT_CODE).status_code == 204


def test_wrong_code_prints_no_values(helper):
    status, output = helper(code=WRONG_CODE)
    assert status == 1
    assert "not valid" in output and printed_values(output) == {}
    assert PASSWORD not in output


def test_mismatched_passwords_are_asked_again(helper):
    status, output = helper(passwords=(PASSWORD, "something else", PASSWORD, PASSWORD))
    assert status == 0
    assert "do not match" in output and "ADMIN_PASSWORD_HASH" in printed_values(output)
    assert PASSWORD not in output and "something else" not in output


def test_passwords_that_never_match_print_nothing(helper):
    typed = ("first-attempt-1", "other-attempt-1", "first-attempt-2", "other-attempt-2",
             "first-attempt-3", "other-attempt-3")
    status, output = helper(passwords=typed)
    assert status == 1
    assert printed_values(output) == {} and "otpauth://" not in output
    assert not any(password in output for password in typed)


def test_username_that_cannot_be_quoted_safely_is_refused(helper):
    status, output = helper(username="it's me")
    assert status == 1 and printed_values(output) == {}
