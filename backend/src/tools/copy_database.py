"""Copy a local SQLite database into an empty database with the same schema (OpenSpec change deploy-to-coolify, D6).

    python -m src.tools.copy_database --source ynab_flow.db [--target-file PATH]

The target connection string (with its password) never goes on the command line: it is read from the
``TARGET_DATABASE_URL`` environment variable, from ``--target-file`` (a file only its owner can read, holding
just the URL), or asked for without echo. It is never printed; output shows it with the password hidden.

The command refuses unless both databases are at the same Alembic revision and the target holds no app data
(sign-in sessions and sign-in state written by signing in are ignored). It then checks every value against
the column it goes to, lists every problem and stops before writing anything if there is one. The copy runs
in one transaction, table by table with parents first, and the row counts are compared at the end. Sign-in
sessions, sign-in state and the Alembic version table are not copied.
"""
import argparse
import getpass
import os
import stat
import sys
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import BigInteger, Integer, SmallInteger, String, Table, create_engine, func, inspect, select, text
from sqlalchemy.engine import Connection, Engine, make_url

from src.models import Base

SKIPPED_TABLES = {"alembic_version", "auth_sessions"}
AUTH_SETTING_PREFIX = "auth_"          # app_settings keys written by signing in (replay guard, suspension)
BATCH_SIZE = 1000
INT_RANGES = {
    SmallInteger: (-2**15, 2**15 - 1),
    BigInteger: (-2**63, 2**63 - 1),
    Integer: (-2**31, 2**31 - 1),
}


class CopyRefused(Exception):
    """The copy cannot run; nothing was written. The message says why."""


def _tables() -> List[Table]:
    return [t for t in Base.metadata.sorted_tables if t.name not in SKIPPED_TABLES]


def _kept(table: Table, row) -> bool:
    return not (table.name == "app_settings" and str(row._mapping["key"]).startswith(AUTH_SETTING_PREFIX))


def _revision(conn: Connection) -> Optional[str]:
    try:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        conn.rollback()
        return None


def _app_rows(conn: Connection, table: Table) -> int:
    query = select(func.count()).select_from(table)
    if table.name == "app_settings":
        query = query.where(~table.c.key.startswith(AUTH_SETTING_PREFIX))
    return conn.execute(query).scalar()


def _int_range(column_type) -> Optional[Tuple[int, int]]:
    for kind, bounds in INT_RANGES.items():           # BigInteger and SmallInteger subclass Integer: checked first
        if isinstance(column_type, kind):
            return bounds
    return None


def value_problems(table: Table, rows: Iterable, target_types: Optional[Dict[str, object]] = None) -> List[str]:
    """Every value the target would reject: too long for its column, a NUL character, an integer out of range.
    ``target_types`` are the target's own column types (reflected); the model's types are the fallback.
    Problems name the table, column and row id, never the value (it may be private)."""
    target_types = target_types or {}
    problems = []
    pk = [c.name for c in table.primary_key.columns]
    for row in rows:
        values = row._mapping
        where = ", ".join(f"{name}={values[name]}" for name in pk)
        for column in table.columns:
            value = values[column.name]
            if value is None:
                continue
            column_type = target_types.get(column.name, column.type)
            if isinstance(value, str):
                length = getattr(column_type, "length", None)
                if isinstance(column_type, String) and length and len(value) > length:
                    problems.append(f"{table.name}.{column.name} ({where}): {len(value)} characters, column allows {length}")
                if "\x00" in value:
                    problems.append(f"{table.name}.{column.name} ({where}): contains a NUL character")
            bounds = _int_range(column_type)
            if bounds and isinstance(value, int) and not isinstance(value, bool) and not bounds[0] <= value <= bounds[1]:
                problems.append(f"{table.name}.{column.name} ({where}): integer out of range")
    return problems


def _check_keys() -> None:
    integer_keys = [t.name for t in _tables() if any(isinstance(c.type, Integer) for c in t.primary_key.columns)]
    if integer_keys:   # their sequences would need resetting after the copy, which this command does not do
        raise CopyRefused(f"Tables with integer keys are not supported: {', '.join(integer_keys)}")


def copy_database(source: Engine, target: Engine, out: Callable[[str], None] = print) -> Dict[str, Tuple[int, int]]:
    """Copy every app table from ``source`` into the empty ``target``; returns {table: (source rows, target rows)}."""
    _check_keys()
    tables = _tables()
    with source.connect() as src, target.connect() as dst:
        source_rev, target_rev = _revision(src), _revision(dst)
        if not source_rev or not target_rev or source_rev != target_rev:
            raise CopyRefused(f"Schema versions differ: source {source_rev or 'none'}, target {target_rev or 'none'}. "
                              "Run `alembic upgrade head` on both first.")
        known = {t.name for t in tables} | SKIPPED_TABLES
        unknown = sorted(name for name in inspect(src).get_table_names() if name not in known)
        if unknown:
            raise CopyRefused(f"Source tables unknown to the app models, which would not be copied: {', '.join(unknown)}")
        filled = [t.name for t in tables if _app_rows(dst, t)]
        if filled:
            raise CopyRefused(f"The target already holds app data in: {', '.join(filled)}. Nothing was copied.")

        out("Checking every value...")
        problems = []
        target_schema = inspect(dst)
        for table in tables:
            target_types = {c["name"]: c["type"] for c in target_schema.get_columns(table.name)}
            problems += value_problems(table, (r for r in src.execute(select(table)) if _kept(table, r)), target_types)
        if problems:
            raise CopyRefused("Values the target would reject (nothing was copied):\n  " + "\n  ".join(problems))

        out("Copying...")
        dst.rollback()                            # end the read transaction the checks opened
        with dst.begin():
            for table in tables:
                batch = []
                for row in src.execute(select(table)):
                    if _kept(table, row):
                        batch.append(dict(row._mapping))
                    if len(batch) >= BATCH_SIZE:
                        dst.execute(table.insert(), batch)
                        batch = []
                if batch:
                    dst.execute(table.insert(), batch)

        counts = {t.name: (_app_rows(src, t), _app_rows(dst, t)) for t in tables}
    width = max(len(name) for name in counts)
    out(f"{'table'.ljust(width)}  {'source':>8}  {'target':>8}")
    for name, (a, b) in counts.items():
        out(f"{name.ljust(width)}  {a:>8}  {b:>8}{'' if a == b else '  MISMATCH'}")
    mismatched = [name for name, (a, b) in counts.items() if a != b]
    if mismatched:
        raise CopyRefused(f"Row counts differ after the copy: {', '.join(mismatched)}")
    return counts


def _read_target(target_file: Optional[str]) -> str:
    if target_file:
        mode = os.stat(target_file).st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise CopyRefused(f"{target_file} can be read by others: run `chmod 600 {target_file}` first.")
        with open(target_file) as f:
            return f.read().strip()
    return os.environ.get("TARGET_DATABASE_URL", "").strip() or getpass.getpass("Target database URL (not shown): ").strip()


def _scrub(message: str, url: str) -> str:
    """Remove the URL and its password from a message, should a driver ever echo them."""
    try:
        password = make_url(url).password
    except Exception:
        password = None
    for secret in (url, password):
        if secret:
            message = message.replace(secret, "***")
    return message


def _engine(url: str) -> Engine:
    # hide_parameters: a failing statement must not echo row values (private data) into the error message
    return create_engine(url, hide_parameters=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.tools.copy_database", description=__doc__.split("\n\n")[0],
                                     allow_abbrev=False)   # "--target URL" must not pass for --target-file
    parser.add_argument("--source", required=True, help="path of the local SQLite database file")
    parser.add_argument("--target-file", help="file holding the target database URL (mode 600); "
                                              "default: TARGET_DATABASE_URL, or asked without echo")
    args = parser.parse_args(argv)
    if not os.path.isfile(args.source):
        print(f"Source database not found: {args.source}", file=sys.stderr)
        return 2
    target_url = ""
    try:
        target_url = _read_target(args.target_file)
        if not target_url:
            raise CopyRefused("No target database URL given.")
        shown = make_url(target_url).render_as_string(hide_password=True)
        print(f"Copying {args.source} into {shown}")
        copy_database(_engine(f"sqlite:///{os.path.abspath(args.source)}"), _engine(target_url))
    except CopyRefused as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:                     # connection or database errors: say what, never the URL
        message = str(exc).splitlines()[0] if str(exc) else ""
        print(f"Failed: {type(exc).__name__}: {_scrub(message, target_url)}", file=sys.stderr)
        return 1
    print("Copy complete: every table has the same number of rows in both databases.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
