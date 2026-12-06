"""Professionals, service areas, issues and their history — with row-level security like every other table.

issue_events is append-only for the API (like the audit log): history is added to, never rewritten.

Revision: 0003
Previous: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.db import rls

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

NOW = sa.text("now()")

CATEGORIES = ("plumbing", "electrical", "hvac", "structural", "appliances", "pests", "locks", "elevator", "cleaning", "other")
URGENCIES = ("low", "normal", "high", "emergency")
STATUSES = (
    "new",
    "under_review",
    "awaiting_quote",
    "awaiting_approval",
    "approved",
    "scheduled",
    "in_progress",
    "awaiting_signoff",
    "closed",
    "cancelled",
)
ACTORS = ("customer", "tenant", "user")
EVENT_KINDS = ("status", "note", "attachment", "assignment", "professional")

TABLES = ["service_areas", "professionals", "professional_service_areas", "issues", "issue_events"]


# The helpers of 0001, copied: a migration stays as it was written, even when later code changes.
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
        "service_areas",
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("cities", postgresql.ARRAY(sa.String(100)), nullable=False),
        sa.UniqueConstraint("organization_id", "name", name="uq_service_areas_organization_id_name"),
    )
    trades = ", ".join(f"'{c}'" for c in CATEGORIES)
    org_table(
        "professionals",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", choice("professionals", "partykind", "individual", "company"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("contact_name", sa.String(200), nullable=True),
        sa.Column("tax_id", sa.String(255), nullable=True),  # encrypted by the application
        sa.Column("tax_id_index", sa.String(64), nullable=True),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("trades", postgresql.ARRAY(sa.String(32)), nullable=False),
        sa.Column("extra_cities", postgresql.ARRAY(sa.String(100)), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("organization_id", "number", name="uq_professionals_organization_id_number"),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name=op.f("ck_professionals_rating_range")),
        sa.CheckConstraint(f"trades <@ ARRAY[{trades}]::varchar[]", name=op.f("ck_professionals_known_trades")),
    )
    org_table(
        "professional_service_areas",
        sa.Column("professional_id", sa.Uuid(), nullable=False),
        sa.Column("service_area_id", sa.Uuid(), nullable=False),
        # Shorter names: the generated ones pass PostgreSQL's 63-character limit.
        same_org_fk("professional_service_areas", "professional_id", "professionals", "fk_professional_service_areas_professional"),
        same_org_fk("professional_service_areas", "service_area_id", "service_areas", "fk_professional_service_areas_service_area"),
        sa.UniqueConstraint("professional_id", "service_area_id", name="uq_professional_service_areas_professional_id_service_area_id"),
    )
    op.create_index("ix_professional_service_areas_professional_id", "professional_service_areas", ["professional_id"])
    op.create_index("ix_professional_service_areas_service_area_id", "professional_service_areas", ["service_area_id"])
    org_table(
        "issues",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("property_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_type", choice("issues", "reporter_type", *ACTORS), nullable=False),
        sa.Column("reporter_id", sa.Uuid(), nullable=False),
        sa.Column("assignee_id", sa.Uuid(), nullable=True),
        sa.Column("professional_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", choice("issues", "issuecategory", *CATEGORIES), nullable=False),
        sa.Column("location", sa.String(200), nullable=True),
        sa.Column("urgency", choice("issues", "urgency", *URGENCIES), nullable=False),
        sa.Column("status", choice("issues", "issuestatus", *STATUSES), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("actual_cost_minor", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint("organization_id", "number", name="uq_issues_organization_id_number"),
        same_org_fk("issues", "property_id", "properties"),
        same_org_fk("issues", "customer_id", "customers"),
        same_org_fk("issues", "professional_id", "professionals"),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"], name="fk_issues_assignee_id_users"),
        sa.CheckConstraint("actual_cost_minor >= 0", name=op.f("ck_issues_cost_not_negative")),
        sa.CheckConstraint(
            "status <> 'closed' OR (closed_at IS NOT NULL AND resolution IS NOT NULL AND actual_cost_minor IS NOT NULL)",
            name=op.f("ck_issues_closed_complete"),
        ),
        sa.CheckConstraint("(closed_at IS NULL) = (status NOT IN ('closed', 'cancelled'))", name=op.f("ck_issues_closed_at_when_done")),
    )
    op.create_index("ix_issues_property_id", "issues", ["property_id"])
    op.create_index("ix_issues_customer_id", "issues", ["customer_id"])
    op.create_index("ix_issues_professional_id", "issues", ["professional_id"])
    org_table(
        "issue_events",
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("kind", choice("issue_events", "issueeventkind", *EVENT_KINDS), nullable=False),
        sa.Column("actor_type", choice("issue_events", "actor_type", *ACTORS), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("from_status", choice("issue_events", "from_status", *STATUSES), nullable=True),
        sa.Column("to_status", choice("issue_events", "to_status", *STATUSES), nullable=True),
        sa.Column("assignee_id", sa.Uuid(), nullable=True),
        sa.Column("professional_id", sa.Uuid(), nullable=True),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("internal", sa.Boolean(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        same_org_fk("issue_events", "issue_id", "issues"),
        same_org_fk("issue_events", "professional_id", "professionals"),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"], name="fk_issue_events_assignee_id_users"),
    )
    op.create_index("ix_issue_events_issue_id", "issue_events", ["issue_id"])

    for table in TABLES:
        for statement in rls.enable_rls_sql(table) + rls.grants_sql(table):
            op.execute(statement)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
