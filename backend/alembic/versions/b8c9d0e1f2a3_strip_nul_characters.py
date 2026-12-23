"""Remove NUL characters from stored text, which PostgreSQL text columns cannot hold

Receipt excerpts taken from PDF text layers could contain NUL characters. SQLite stores them; PostgreSQL
refuses them, so a local database could not be copied to the hosted one. Text extraction now drops them
(src/mail/extract.py); this removes the ones already stored. Nothing to do on PostgreSQL.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-23
"""
from alembic import op
import sqlalchemy as sa

revision = 'b8c9d0e1f2a3'
down_revision = 'a7b8c9d0e1f2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    inspector = sa.inspect(bind)
    for table in inspector.get_table_names():
        if table == "alembic_version":
            continue
        for column in inspector.get_columns(table):
            if not isinstance(column["type"], (sa.String, sa.Text)):
                continue
            name = column["name"]
            # SQLite's replace() stops at a NUL in its pattern, so the rows are cleaned here instead
            rows = bind.execute(sa.text(
                f'SELECT rowid, "{name}" FROM "{table}" WHERE instr("{name}", char(0)) > 0')).fetchall()
            for rowid, value in rows:
                bind.execute(sa.text(f'UPDATE "{table}" SET "{name}" = :value WHERE rowid = :rowid'),
                             {"value": value.replace("\x00", ""), "rowid": rowid})


def downgrade() -> None:
    pass    # the removed characters carried no meaning and are not restored
