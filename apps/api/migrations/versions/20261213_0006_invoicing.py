"""Invoicing through Green Invoice (morning): VAT settings, the connection, and the documents issued.

- organizations: vat_mode (before VAT / including VAT / exempt) and vat_rate.
- customers: invoicing_client_id, the same customer in Green Invoice.
- invoicing_accounts: one per organization; the API key encrypted by the application.
- issued_documents: one per payment; added, then only the outcome columns change.

Revision: 0006
Previous: 0005
"""

import sqlalchemy as sa
from alembic import op

from app.db import rls

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

NOW = sa.text("now()")

TABLES = ["invoicing_accounts", "issued_documents"]


# The helpers of 0005, copied: a migration stays as it was written, even when later code changes.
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


def upgrade() -> None:
    vat_mode = choice("organizations", "vatmode", "before_vat", "including_vat", "exempt")
    op.add_column("organizations", sa.Column("vat_mode", vat_mode, server_default="before_vat", nullable=False))
    op.add_column("organizations", sa.Column("vat_rate", sa.Numeric(4, 2), server_default="18.00", nullable=False))
    op.add_column("customers", sa.Column("invoicing_client_id", sa.String(64), nullable=True))

    environment = ("sandbox", "production")
    org_table(
        "invoicing_accounts",
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("environment", choice("invoicing_accounts", "invoicingenvironment", *environment), nullable=False),
        sa.Column("key_id", sa.String(500), nullable=False),  # encrypted by the application
        sa.Column("key_secret", sa.String(500), nullable=False),  # encrypted by the application
        sa.Column("key_hint", sa.String(8), nullable=False),
        sa.Column("issue_on_verify", sa.Boolean(), nullable=False),
        sa.Column("connected_by", sa.Uuid(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["connected_by"], ["users.id"], name="fk_invoicing_accounts_connected_by_users"),
        sa.UniqueConstraint("organization_id", name="uq_invoicing_accounts_one_per_organization"),
    )
    org_table(
        "issued_documents",
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("environment", choice("issued_documents", "invoicingenvironment", *environment), nullable=False),
        sa.Column("document_type", sa.SmallInteger(), nullable=False),
        sa.Column("reference", sa.String(32), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=True),
        sa.Column("status", choice("issued_documents", "documentstatus", "pending", "issued", "failed"), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False),
        sa.Column("external_id", sa.String(64), nullable=True),
        sa.Column("number", sa.String(32), nullable=True),
        sa.Column("url", sa.String(500), nullable=True),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["organization_id", "payment_id"],
            ["payments.organization_id", "payments.id"],
            name="fk_issued_documents_organization_id_payment_id_payments",
        ),
        sa.ForeignKeyConstraint(["requested_by"], ["users.id"], name="fk_issued_documents_requested_by_users"),
        sa.UniqueConstraint("organization_id", "payment_id", name="uq_issued_documents_organization_id_payment_id"),
        sa.UniqueConstraint("reference", name="uq_issued_documents_reference"),
        sa.CheckConstraint("(status = 'issued') = (issued_at IS NOT NULL)", name=op.f("ck_issued_documents_issued_when_done")),
    )
    op.create_index("ix_issued_documents_status", "issued_documents", ["organization_id", "status"])

    for table in TABLES:
        for statement in rls.enable_rls_sql(table) + rls.grants_sql(table):
            op.execute(statement)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
    op.drop_column("customers", "invoicing_client_id")
    op.drop_column("organizations", "vat_rate")
    op.drop_column("organizations", "vat_mode")
