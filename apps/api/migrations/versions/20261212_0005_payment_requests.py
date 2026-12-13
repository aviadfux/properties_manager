"""Payment requests, payments, reminder rules and outgoing messages — with row-level security.

Payments and messages are added, never deleted; the API may change only their status columns.
`app_organization_ids()` lets the reminder job (role pm_app) find the organizations to visit: it returns
ids only, and each organization is then read in its own transaction, under row-level security.

Revision: 0005
Previous: 0004
"""

import sqlalchemy as sa
from alembic import op

from app.db import rls

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

NOW = sa.text("now()")

TABLES = ["reminder_rules", "payment_requests", "payments", "outgoing_messages"]
MESSAGE_STATUSES = ("ready", "queued", "sent", "delivered", "failed", "withdrawn")


# The helpers of 0004, copied: a migration stays as it was written, even when later code changes.
def choice(table: str, name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=op.f(f"ck_{table}_{name}"), native_enum=False, create_constraint=True, length=32)


def org_table(name: str, *items: sa.schema.SchemaItem) -> None:
    op.create_table(
        name,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        *items,
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id", name=f"pk_{name}"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], name=f"fk_{name}_organization_id_organizations"),
        sa.UniqueConstraint("organization_id", "id", name=f"uq_{name}_organization_id_id"),
    )
    op.create_index(f"ix_{name}_organization_id", name, ["organization_id"])


def same_org_fk(table: str, column: str, target: str, name: str | None = None) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["organization_id", column], [f"{target}.organization_id", f"{target}.id"], name=name or f"fk_{table}_organization_id_{column}_{target}"
    )


def upgrade() -> None:
    org_table(
        "reminder_rules",
        sa.Column("anchor", choice("reminder_rules", "reminderanchor", "issue_date", "due_date"), nullable=False),
        sa.Column("offset_days", sa.SmallInteger(), nullable=False),
        sa.Column("channel", choice("reminder_rules", "rulechannel", "preferred", "whatsapp", "email"), nullable=False),
        sa.Column("template_id", sa.Uuid(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        same_org_fk("reminder_rules", "template_id", "form_templates"),
        sa.CheckConstraint("offset_days BETWEEN -60 AND 120", name=op.f("ck_reminder_rules_offset_range")),
    )
    org_table(
        "payment_requests",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=True),
        sa.Column("description", sa.String(300), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("state", choice("payment_requests", "requeststate", "scheduled", "sent", "paused", "cancelled"), nullable=False),
        sa.Column("paused_reason", sa.String(300), nullable=True),
        sa.Column("review_date", sa.Date(), nullable=True),
        sa.Column("cancelled_reason", sa.String(300), nullable=True),
        sa.UniqueConstraint("organization_id", "number", name="uq_payment_requests_organization_id_number"),
        same_org_fk("payment_requests", "customer_id", "customers"),
        same_org_fk("payment_requests", "property_id", "properties"),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_payment_requests_amount_positive")),
        sa.CheckConstraint("due_date >= issue_date", name=op.f("ck_payment_requests_dates_in_order")),
        sa.CheckConstraint("state <> 'paused' OR paused_reason IS NOT NULL", name=op.f("ck_payment_requests_paused_with_reason")),
    )
    op.create_index("ix_payment_requests_customer_id", "payment_requests", ["customer_id"])
    op.create_index("ix_payment_requests_property_id", "payment_requests", ["property_id"])
    org_table(
        "payments",
        sa.Column("payment_request_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("method", choice("payments", "paymentmethod", "bank_transfer", "other"), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("recorded_by", sa.Uuid(), nullable=False),
        sa.Column("status", choice("payments", "paymentstatus", "pending", "verified", "rejected"), nullable=False),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_reason", sa.String(300), nullable=True),
        same_org_fk("payments", "payment_request_id", "payment_requests"),
        sa.ForeignKeyConstraint(["recorded_by"], ["users.id"], name="fk_payments_recorded_by_users"),
        sa.ForeignKeyConstraint(["decided_by"], ["users.id"], name="fk_payments_decided_by_users"),
        sa.CheckConstraint("amount_minor > 0", name=op.f("ck_payments_amount_positive")),
        sa.CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name=op.f("ck_payments_decided_when_done")),
        sa.CheckConstraint("status <> 'rejected' OR rejected_reason IS NOT NULL", name=op.f("ck_payments_rejected_with_reason")),
    )
    op.create_index("ix_payments_payment_request_id", "payments", ["payment_request_id"])
    org_table(
        "outgoing_messages",
        sa.Column("payment_request_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("rule_id", sa.Uuid(), nullable=True),
        sa.Column("template_id", sa.Uuid(), nullable=True),
        sa.Column("channel", choice("outgoing_messages", "messagechannel", "whatsapp", "email"), nullable=False),
        sa.Column("to", sa.String(320), nullable=False),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", choice("outgoing_messages", "messagestatus", *MESSAGE_STATUSES), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("error", sa.String(64), nullable=True),
        same_org_fk("outgoing_messages", "payment_request_id", "payment_requests", "fk_outgoing_messages_payment_request"),
        same_org_fk("outgoing_messages", "customer_id", "customers"),
        same_org_fk("outgoing_messages", "rule_id", "reminder_rules"),
        same_org_fk("outgoing_messages", "template_id", "form_templates"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], name="fk_outgoing_messages_created_by_users"),
        sa.UniqueConstraint("payment_request_id", "rule_id", name="uq_outgoing_messages_payment_request_id_rule_id"),
    )
    op.create_index("ix_outgoing_messages_payment_request_id", "outgoing_messages", ["payment_request_id"])
    op.create_index("ix_outgoing_messages_customer_id", "outgoing_messages", ["customer_id"])
    op.create_index("ix_outgoing_messages_status", "outgoing_messages", ["organization_id", "status"])

    for table in TABLES:
        for statement in rls.enable_rls_sql(table) + rls.grants_sql(table):
            op.execute(statement)

    op.execute(
        "CREATE FUNCTION app_organization_ids() RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER "
        "SET search_path = public AS 'SELECT id FROM organizations ORDER BY created_at'"
    )
    op.execute("REVOKE ALL ON FUNCTION app_organization_ids() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app_organization_ids() TO {rls.APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION app_organization_ids()")
    for table in reversed(TABLES):
        op.drop_table(table)
