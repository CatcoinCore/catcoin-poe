"""Quiz access codes for participants without a Catcoin account.

An attempt now belongs to either a member (user_id) or an access code.

Revision ID: add_quiz_access_codes
Revises: add_quiz_tables
Create Date: 2026-12-10

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "add_quiz_access_codes"
down_revision = "add_quiz_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app also runs Base.metadata.create_all on startup, so the table, and
    # even the new quiz_attempts columns, may already exist.
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names(schema="public"))

    if "quiz_access_codes" not in tables:
        op.create_table(
            "quiz_access_codes",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("batch", sa.String(80), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column(
                "created_by",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("batch", "seq", name="uq_quiz_access_code_batch_seq"),
        )
        op.create_index("ix_quiz_access_codes_batch", "quiz_access_codes", ["batch"])

    columns = {c["name"] for c in inspector.get_columns("quiz_attempts", schema="public")}
    if "access_code_id" not in columns:
        op.add_column(
            "quiz_attempts",
            sa.Column(
                "access_code_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("quiz_access_codes.id", ondelete="CASCADE"),
                nullable=True,
            ),
        )
        op.create_unique_constraint(
            "quiz_attempts_access_code_id_key", "quiz_attempts", ["access_code_id"]
        )
    op.alter_column("quiz_attempts", "user_id", existing_type=postgresql.UUID(), nullable=True)

    checks = {c["name"] for c in inspector.get_check_constraints("quiz_attempts", schema="public")}
    if "ck_quiz_attempt_one_owner" not in checks:
        op.create_check_constraint(
            "ck_quiz_attempt_one_owner",
            "quiz_attempts",
            "(user_id IS NULL) <> (access_code_id IS NULL)",
        )


def downgrade() -> None:
    op.drop_constraint("ck_quiz_attempt_one_owner", "quiz_attempts", type_="check")
    # Code-holder attempts have no member to fall back to.
    op.execute("DELETE FROM quiz_attempts WHERE user_id IS NULL")
    op.alter_column("quiz_attempts", "user_id", existing_type=postgresql.UUID(), nullable=False)
    op.drop_constraint("quiz_attempts_access_code_id_key", "quiz_attempts", type_="unique")
    op.drop_column("quiz_attempts", "access_code_id")
    op.drop_table("quiz_access_codes")
