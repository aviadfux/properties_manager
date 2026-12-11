"""Organization details for documents, form templates and management agreements — with row-level security.

Revision: 0004
Previous: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.db import rls

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

NOW = sa.text("now()")

CONTEXTS = ("lease", "property", "customer", "tenant", "issue", "payment_request", "agreement")
FEE_MODELS = ("fixed", "percent_of_rent", "percent_with_minimum")

TABLES = ["form_templates", "management_agreements", "agreement_properties"]
# The company's own details; bank_details is encrypted by the application.
ORGANIZATION_COLUMNS = [("tax_id", 20), ("representative", 200), ("phone", 20), ("email", 320), ("address", 300), ("bank_details", 500)]


# The helpers of 0003, copied: a migration stays as it was written, even when later code changes.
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
    for name, length in ORGANIZATION_COLUMNS:
        op.add_column("organizations", sa.Column(name, sa.String(length), nullable=True))

    org_table(
        "form_templates",
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("context", choice("form_templates", "formcontext", *CONTEXTS), nullable=False),
        sa.Column("kind", choice("form_templates", "templatekind", "document", "message"), nullable=False),
        sa.Column("body", postgresql.JSONB(), nullable=False),
        sa.Column("importable", sa.Boolean(), nullable=False),
        sa.CheckConstraint("body <> '{}'::jsonb", name=op.f("ck_form_templates_body_not_empty")),
        sa.CheckConstraint("NOT importable OR context = 'agreement'", name=op.f("ck_form_templates_importable_agreement_only")),
    )
    org_table(
        "management_agreements",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("fee_model", choice("management_agreements", "feemodel", *FEE_MODELS), nullable=False),
        sa.Column("fee_minor", sa.BigInteger(), nullable=True),
        sa.Column("fee_percent", sa.Numeric(5, 2), nullable=True),
        sa.Column("plus_vat", sa.Boolean(), nullable=False),
        sa.Column("billing_frequency", choice("management_agreements", "billingfrequency", "monthly", "quarterly"), nullable=False),
        sa.Column("approval_threshold_minor", sa.BigInteger(), nullable=True),
        sa.Column("language", choice("management_agreements", "language", "he", "en"), nullable=False),
        sa.Column("source", choice("management_agreements", "agreementsource", "generated", "imported"), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("signed_at", sa.Date(), nullable=True),
        sa.UniqueConstraint("organization_id", "number", name="uq_management_agreements_organization_id_number"),
        same_org_fk("management_agreements", "customer_id", "customers"),
        sa.CheckConstraint("end_date IS NULL OR end_date > start_date", name=op.f("ck_management_agreements_dates_in_order")),
        sa.CheckConstraint(
            "(fee_model = 'fixed' AND fee_minor IS NOT NULL AND fee_percent IS NULL)"
            " OR (fee_model = 'percent_of_rent' AND fee_percent IS NOT NULL AND fee_minor IS NULL)"
            " OR (fee_model = 'percent_with_minimum' AND fee_percent IS NOT NULL AND fee_minor IS NOT NULL)",
            name=op.f("ck_management_agreements_fee_matches_model"),
        ),
        sa.CheckConstraint("fee_percent > 0 AND fee_percent <= 100", name=op.f("ck_management_agreements_fee_percent_range")),
        sa.CheckConstraint("fee_minor >= 0", name=op.f("ck_management_agreements_fee_not_negative")),
        sa.CheckConstraint("approval_threshold_minor >= 0", name=op.f("ck_management_agreements_threshold_not_negative")),
    )
    op.create_index("ix_management_agreements_customer_id", "management_agreements", ["customer_id"])
    org_table(
        "agreement_properties",
        sa.Column("agreement_id", sa.Uuid(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        same_org_fk("agreement_properties", "agreement_id", "management_agreements", "fk_agreement_properties_agreement"),
        same_org_fk("agreement_properties", "property_id", "properties", "fk_agreement_properties_property"),
        sa.UniqueConstraint("agreement_id", "property_id", name="uq_agreement_properties_agreement_id_property_id"),
        sa.UniqueConstraint("agreement_id", "position", name="uq_agreement_properties_agreement_id_position"),
    )
    op.create_index("ix_agreement_properties_agreement_id", "agreement_properties", ["agreement_id"])
    op.create_index("ix_agreement_properties_property_id", "agreement_properties", ["property_id"])

    for table in TABLES:
        for statement in rls.enable_rls_sql(table) + rls.grants_sql(table):
            op.execute(statement)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
    for name, _ in reversed(ORGANIZATION_COLUMNS):
        op.drop_column("organizations", name)
