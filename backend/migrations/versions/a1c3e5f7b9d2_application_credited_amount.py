"""The application + enrollment fees count towards the allotted plot's paid amount; track how much was credited.

Revision ID: a1c3e5f7b9d2
Revises: f5b7d9e1a3c4
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a1c3e5f7b9d2"
down_revision = "f5b7d9e1a3c4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.add_column(sa.Column("credited_amount", sa.Numeric(18, 2), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("applications") as batch:
        batch.drop_column("credited_amount")
