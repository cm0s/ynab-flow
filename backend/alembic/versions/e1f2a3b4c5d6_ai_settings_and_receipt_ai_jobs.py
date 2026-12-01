"""AI settings set from the app, and background runs reading many receipts with AI

Revision ID: e1f2a3b4c5d6
Revises: d4e5f6a7b8c9
"""
from alembic import op
import sqlalchemy as sa

revision = 'e1f2a3b4c5d6'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'app_settings',
        sa.Column('key', sa.String(), primary_key=True),
        sa.Column('value', sa.Text(), nullable=False, server_default=''),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_table(
        'receipt_ai_jobs',
        sa.Column('id', sa.String(), primary_key=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('total', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('done', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('failed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('left_out', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('budget_reached', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('model', sa.String(), nullable=False, server_default=''),
        sa.Column('receipt_ids_json', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('errors_json', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('message', sa.String(), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('receipt_ai_jobs')
    op.drop_table('app_settings')
