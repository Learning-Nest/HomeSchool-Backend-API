"""Release setting: whether a child gets at most one set a day

Revision ID: 0013
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE content.release_policies ADD COLUMN one_set_per_day boolean NOT NULL DEFAULT true")


def downgrade() -> None:
    op.execute("ALTER TABLE content.release_policies DROP COLUMN one_set_per_day")
