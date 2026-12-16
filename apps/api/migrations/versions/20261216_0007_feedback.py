"""Feedback from the people using the system, and the conversation on it, with row-level security.

feedback_notes is append-only for the API (like issue_events): a conversation is added to, never rewritten.

Revision: 0007
Previous: 0006
"""

import sqlalchemy as sa
from alembic import op

from app.db import rls

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

NOW = sa.text("now()")

KINDS = ("problem", "suggestion", "question", "error")
STATUSES = ("new", "in_progress", "done", "wont_do")

TABLES = ["feedback", "feedback_notes"]


# The helpers of 0006, copied: a migration stays as it was written, even when later code changes.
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
        "feedback",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("kind", choice("feedback", "feedbackkind", *KINDS), nullable=False),
        sa.Column("status", choice("feedback", "feedbackstatus", *STATUSES), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("page", sa.String(200), nullable=True),
        sa.Column("reporter_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=True),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["reporter_id"], ["users.id"], name="fk_feedback_reporter_id_users"),
        sa.UniqueConstraint("organization_id", "number", name="uq_feedback_organization_id_number"),
        sa.CheckConstraint("occurrences >= 1", name=op.f("ck_feedback_occurrences_positive")),
        sa.CheckConstraint("(kind = 'error') = (fingerprint IS NOT NULL)", name=op.f("ck_feedback_fingerprint_for_errors")),
    )
    op.create_index("ix_feedback_fingerprint", "feedback", ["organization_id", "fingerprint"])
    org_table(
        "feedback_notes",
        sa.Column("feedback_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("from_support", sa.Boolean(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        same_org_fk("feedback_notes", "feedback_id", "feedback"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], name="fk_feedback_notes_author_id_users"),
    )
    op.create_index("ix_feedback_notes_feedback_id", "feedback_notes", ["feedback_id"])

    for table in TABLES:
        for statement in rls.enable_rls_sql(table) + rls.grants_sql(table):
            op.execute(statement)


def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_table(table)
