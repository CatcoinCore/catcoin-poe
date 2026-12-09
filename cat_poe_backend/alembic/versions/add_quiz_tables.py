"""Members-only quiz: question bank, tickets, attempts.

Revision ID: add_quiz_tables
Revises: add_referral_milestone_bonus
Create Date: 2026-12-09

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "add_quiz_tables"
down_revision = "add_referral_milestone_bonus"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app also runs Base.metadata.create_all on startup, so any of these
    # may already exist.
    existing = set(sa.inspect(op.get_bind()).get_table_names(schema="public"))

    if "quiz_questions" not in existing:
        op.create_table(
            "quiz_questions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("text", sa.String(), nullable=False),
            sa.Column("options", postgresql.JSONB(), nullable=False),
            sa.Column("correct_index", sa.Integer(), nullable=False),
            sa.Column("weight", sa.Float(), nullable=False, server_default="1"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )

    if "quiz_tickets" not in existing:
        op.create_table(
            "quiz_tickets",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "user_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("used_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_quiz_tickets_user_id", "quiz_tickets", ["user_id"])

    if "quiz_attempts" not in existing:
        op.create_table(
            "quiz_attempts",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "user_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
                unique=True,
            ),
            sa.Column("session_token_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("total_questions", sa.Integer(), nullable=False),
            sa.Column("open_position", sa.Integer(), nullable=True),
            sa.Column("score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("max_score", sa.Float(), nullable=False, server_default="0"),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("deadline_at", sa.DateTime(), nullable=True),
            sa.Column("finished_at", sa.DateTime(), nullable=True),
        )

    if "quiz_attempt_questions" not in existing:
        op.create_table(
            "quiz_attempt_questions",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                "attempt_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("quiz_attempts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "question_id",
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey("quiz_questions.id"),
                nullable=False,
            ),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("option_order", postgresql.JSONB(), nullable=False),
            sa.Column("weight", sa.Float(), nullable=False),
            sa.Column("served_at", sa.DateTime(), nullable=True),
            sa.Column("answered_at", sa.DateTime(), nullable=True),
            sa.Column("time_ms", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("selected_index", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
            sa.Column("score", sa.Float(), nullable=False, server_default="0"),
            sa.UniqueConstraint(
                "attempt_id", "position", name="uq_quiz_attempt_question_position"
            ),
        )
        op.create_index(
            "ix_quiz_attempt_questions_attempt_id",
            "quiz_attempt_questions",
            ["attempt_id"],
        )


def downgrade() -> None:
    op.drop_table("quiz_attempt_questions")
    op.drop_table("quiz_attempts")
    op.drop_table("quiz_tickets")
    op.drop_table("quiz_questions")
