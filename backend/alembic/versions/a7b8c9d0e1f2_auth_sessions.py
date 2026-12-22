"""Server-side sessions for the built-in admin sign-in

Revision ID: a7b8c9d0e1f2
Revises: e1f2a3b4c5d6
"""
from alembic import op
import sqlalchemy as sa

revision = 'a7b8c9d0e1f2'
down_revision = 'e1f2a3b4c5d6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'auth_sessions',
        sa.Column('id', sa.String(64), primary_key=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('credential_fingerprint', sa.String(64), nullable=False),
        sa.Column('user_agent', sa.String(200), nullable=False, server_default=''),
    )


def downgrade() -> None:
    op.drop_table('auth_sessions')
