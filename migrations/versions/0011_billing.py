"""Billing: free trial, existing-family grant, Google Play fixed-period (prepaid) purchases and reminders.

Additive only, so the previous app version keeps working. Nothing is enforced until BILLING_ENFORCED=true.

* family_access: one row per family with its free periods (trial, existing-family grant).
* subscriptions: one row per Google Play purchase token.
* trial_ledger: keyed hash of every phone number that has had a trial. Deliberately has NO family or user key, so it
  survives account deletion.
* billing_reminders: which reminder has already been emailed.
* guardian_verifications.phone_hash: the same keyed hash, set when an SMS code is requested.

The family tables use row-level security like other family data, with one extra door: the Play webhook and the
scheduled billing job set app.billing_service = 'on' for their own transaction, because no parent is signed in there.

Revision ID: 0011
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

UP = """
CREATE TABLE family_access (
  family_id uuid PRIMARY KEY REFERENCES families(id) ON DELETE CASCADE,
  trial_start timestamptz,
  trial_end timestamptz,
  comp_end timestamptz,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE subscriptions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
  provider text NOT NULL DEFAULT 'play' CHECK (provider IN ('play')),
  product_id text NOT NULL,
  base_plan_id text,
  purchase_token text NOT NULL UNIQUE,
  order_id text,
  status text NOT NULL CHECK (status IN ('pending', 'active', 'superseded', 'revoked')),
  current_period_end timestamptz,
  bonus_seconds bigint NOT NULL DEFAULT 0,
  acknowledged boolean NOT NULL DEFAULT false,
  test_purchase boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_subscriptions_family ON subscriptions (family_id, status);

CREATE TABLE trial_ledger (
  phone_hash text PRIMARY KEY,
  granted_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE billing_reminders (
  family_id uuid NOT NULL REFERENCES families(id) ON DELETE CASCADE,
  kind text NOT NULL,
  access_end timestamptz NOT NULL,
  sent_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (family_id, kind, access_end)
);

ALTER TABLE guardian_verifications ADD COLUMN phone_hash text;
"""

DOWN = """
ALTER TABLE guardian_verifications DROP COLUMN IF EXISTS phone_hash;
DROP TABLE IF EXISTS billing_reminders, trial_ledger, subscriptions, family_access;
"""

RLS_TABLES = ["family_access", "subscriptions", "billing_reminders"]
POLICY = "app_can_access_family(family_id) OR current_setting('app.billing_service', true) = 'on'"


def upgrade() -> None:
    op.execute(UP)
    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY family_isolation ON {table} USING ({POLICY}) WITH CHECK ({POLICY})")


def downgrade() -> None:
    op.execute(DOWN)
