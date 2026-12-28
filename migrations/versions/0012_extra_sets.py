"""A parent can release one more set on a day that already has one

* assignment_batches.extra: true for such a set
* the one-set-per-day guard now covers only the sets the daily release makes by itself

Revision ID: 0012
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE assignment_batches ADD COLUMN extra boolean NOT NULL DEFAULT false")
    op.execute("DROP INDEX ux_batches_child_day")
    op.execute("CREATE UNIQUE INDEX ux_batches_child_day ON assignment_batches (child_id, released_on) WHERE NOT extra")


def downgrade() -> None:
    op.execute("DROP INDEX ux_batches_child_day")
    # The old guard allows one set a day, so the extra sets' rows go; their activities stay in the plan.
    op.execute("UPDATE plan_items SET batch_id = NULL WHERE batch_id IN (SELECT id FROM assignment_batches WHERE extra)")
    op.execute("DELETE FROM assignment_batches WHERE extra")
    op.execute("CREATE UNIQUE INDEX ux_batches_child_day ON assignment_batches (child_id, released_on)")
    op.execute("ALTER TABLE assignment_batches DROP COLUMN extra")
