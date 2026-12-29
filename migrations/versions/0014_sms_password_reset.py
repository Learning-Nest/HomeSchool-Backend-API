"""Forgot password by SMS: one row per code sent. Additive only.

The number is stored only as the same keyed hash used for guardian verification. The table has no row-level security
(like users and refresh_tokens): it is read before anyone is signed in.

Revision ID: 0014
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE password_reset_codes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  otp_hash text,
  expires_at timestamptz NOT NULL,
  attempts integer NOT NULL DEFAULT 0,
  used_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_password_reset_codes_user ON password_reset_codes (user_id, created_at);
"""

DOWN = """
DROP TABLE IF EXISTS password_reset_codes;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)
