"""persist LangGraph multi-agent workflow results

Revision ID: ab86c2e41d5f
Revises: f82d4c610a3b
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "ab86c2e41d5f"
down_revision: Union[str, Sequence[str], None] = "f82d4c610a3b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "multi_agent_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("current_step", sa.String(length=32), nullable=True),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'failed', 'succeeded')",
            name="ck_multi_agent_runs_status",
        ),
        sa.CheckConstraint(
            "current_step IS NULL OR current_step IN "
            "('classifier', 'extractor', 'compliance', 'reviewer')",
            name="ck_multi_agent_runs_current_step",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "source_sha256",
            name="uq_multi_agent_runs_document_source",
        ),
    )
    op.create_index(
        op.f("ix_multi_agent_runs_document_id"),
        "multi_agent_runs",
        ["document_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_multi_agent_runs_document_id"),
        table_name="multi_agent_runs",
    )
    op.drop_table("multi_agent_runs")
