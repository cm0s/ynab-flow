"""Copying the local database into an empty hosted one (src/tools/copy_database.py), SQLite to SQLite.

PostgreSQL itself is exercised by the rehearsal in the deploy-to-coolify change; these tests cover the rules:
refusals leave the target unchanged, sign-in data is not copied, counts match, the password never shows.
"""
import os
from datetime import datetime

import pytest
from sqlalchemy import String, create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from src.models import Account, AppSetting, AuthSession, Base, Plan, Rule
from src.tools import copy_database as tool
from src.tools.copy_database import CopyRefused, copy_database, value_problems

REV = "a7b8c9d0e1f2"
NOW = datetime(2026, 12, 23, 10, 0, 0)


def make_db(path, rev=REV):
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        if rev:
            conn.execute(text("INSERT INTO alembic_version VALUES (:rev)"), {"rev": rev})
    return engine


def fill(engine, plan_name="Budget"):
    db = sessionmaker(bind=engine)()
    db.add(Plan(id="plan-1", ynab_plan_id="y-plan", name=plan_name, created_at=NOW, updated_at=NOW))
    db.flush()
    db.add_all([
        Account(id="acc-1", plan_id="plan-1", ynab_account_id="y-acc", name="Card", type="creditCard"),
        Rule(id="rule-1", plan_id="plan-1", name="Coop", pattern="COOP", priority=2_000_000_000),
        AppSetting(key="ai_items_model", value="claude-sonnet-5-5", updated_at=NOW),
        AppSetting(key="auth_last_totp_step", value="60000000", updated_at=NOW),
        AuthSession(id="a" * 64, created_at=NOW, last_seen_at=NOW, expires_at=NOW,
                    credential_fingerprint="f" * 64, user_agent="test"),
    ])
    db.commit()
    db.close()


def count(engine, table, where=None):
    with engine.connect() as conn:
        query = select(func.count()).select_from(Base.metadata.tables[table])
        return conn.execute(query if where is None else query.where(where)).scalar()


@pytest.fixture()
def source(tmp_path):
    engine = make_db(tmp_path / "source.db")
    fill(engine)
    return engine


@pytest.fixture()
def target(tmp_path):
    return make_db(tmp_path / "target.db")


def test_full_copy_matches_counts_and_leaves_sign_in_data_behind(source, target):
    lines = []
    counts = copy_database(source, target, out=lines.append)
    assert counts["plans"] == (1, 1) and counts["accounts"] == (1, 1) and counts["rules"] == (1, 1)
    assert all(a == b for a, b in counts.values())
    assert "auth_sessions" not in counts
    assert count(target, "auth_sessions") == 0
    settings = Base.metadata.tables["app_settings"]
    with target.connect() as conn:
        assert [r.key for r in conn.execute(select(settings))] == ["ai_items_model"]
        plan = conn.execute(select(Base.metadata.tables["plans"])).one()
    assert plan.name == "Budget" and plan.created_at == NOW          # types survive the copy
    assert any(line.startswith("plans") for line in lines)


def test_target_with_app_data_is_refused_and_unchanged(source, target):
    fill(target, plan_name="Already here")
    with pytest.raises(CopyRefused, match="already holds app data in: .*plans"):
        copy_database(source, target, out=lambda _: None)
    with target.connect() as conn:
        assert conn.execute(select(Base.metadata.tables["plans"].c.name)).scalars().all() == ["Already here"]


def test_sign_in_rows_in_the_target_do_not_count_as_app_data(source, target):
    db = sessionmaker(bind=target)()
    db.add_all([AuthSession(id="b" * 64, created_at=NOW, last_seen_at=NOW, expires_at=NOW,
                            credential_fingerprint="f" * 64),
                AppSetting(key="auth_code_failures", value="[]", updated_at=NOW)])
    db.commit()
    db.close()
    copy_database(source, target, out=lambda _: None)
    assert count(target, "plans") == 1


def test_different_schema_versions_are_refused(source, tmp_path):
    older = make_db(tmp_path / "older.db", rev="e1f2a3b4c5d6")
    with pytest.raises(CopyRefused, match="source a7b8c9d0e1f2, target e1f2a3b4c5d6"):
        copy_database(source, older, out=lambda _: None)
    empty = make_db(tmp_path / "unmigrated.db", rev=None)
    with pytest.raises(CopyRefused, match="target none"):
        copy_database(source, empty, out=lambda _: None)


def test_unknown_source_table_is_refused(source, target):
    with source.begin() as conn:
        conn.execute(text("CREATE TABLE leftover (id INTEGER)"))
    with pytest.raises(CopyRefused, match="unknown to the app models.*leftover"):
        copy_database(source, target, out=lambda _: None)


def test_value_the_target_would_reject_stops_everything(tmp_path, target):
    source = make_db(tmp_path / "nul.db")
    fill(source, plan_name="Bud\x00get")
    with pytest.raises(CopyRefused) as refused:
        copy_database(source, target, out=lambda _: None)
    assert "plans.name (id=plan-1): contains a NUL character" in str(refused.value)
    assert "Bud" not in str(refused.value)                             # never the value itself
    assert count(target, "plans") == 0 and count(target, "accounts") == 0


def test_length_and_integer_limits_come_from_the_target_columns(source):
    from sqlalchemy import SmallInteger
    plans, rules = Base.metadata.tables["plans"], Base.metadata.tables["rules"]
    with source.connect() as conn:
        problems = value_problems(plans, conn.execute(select(plans)), {"name": String(3)})
        problems += value_problems(rules, conn.execute(select(rules)), {"priority": SmallInteger()})
    assert problems == ["plans.name (id=plan-1): 6 characters, column allows 3",
                        "rules.priority (id=rule-1): integer out of range"]


def test_command_line_keeps_the_password_out_of_sight(source, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TARGET_DATABASE_URL", "postgresql://ynab:s3cret-pw@127.0.0.1:1/ynab")
    status = tool.main(["--source", str(tmp_path / "source.db")])
    output = capsys.readouterr()
    assert status == 1
    assert "s3cret-pw" not in output.out + output.err
    assert "***" in output.out and "Failed:" in output.err
    with pytest.raises(SystemExit):
        tool.main(["--source", str(tmp_path / "source.db"), "--target", "postgresql://x"])   # no such option


def test_target_file_must_be_private(source, target, tmp_path, capsys):
    url_file = tmp_path / "target-url"
    url_file.write_text(f"sqlite:///{tmp_path / 'target.db'}\n")
    os.chmod(url_file, 0o644)
    assert tool.main(["--source", str(tmp_path / "source.db"), "--target-file", str(url_file)]) == 1
    assert "chmod 600" in capsys.readouterr().err
    os.chmod(url_file, 0o600)
    assert tool.main(["--source", str(tmp_path / "source.db"), "--target-file", str(url_file)]) == 0
    assert "Copy complete" in capsys.readouterr().out
    assert count(target, "plans") == 1
