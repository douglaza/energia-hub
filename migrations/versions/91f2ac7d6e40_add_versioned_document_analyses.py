"""add versioned document analyses

Revision ID: 91f2ac7d6e40
Revises: 8d21f6c4a790
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "91f2ac7d6e40"
down_revision: Union[str, Sequence[str], None] = "8d21f6c4a790"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "analyses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("extraction_method", sa.String(length=40), nullable=False),
        sa.Column("ocr_pages", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "version > 0",
            name="ck_analyses_version_positive",
        ),
        sa.CheckConstraint(
            "status IN ('processing', 'succeeded', 'failed')",
            name="ck_analyses_status",
        ),
        sa.CheckConstraint(
            "(status = 'processing' AND result IS NULL AND error_code IS NULL "
            "AND error_message IS NULL) OR "
            "(status = 'succeeded' AND result IS NOT NULL AND error_code IS NULL "
            "AND error_message IS NULL) OR "
            "(status = 'failed' AND result IS NULL AND error_code IS NOT NULL "
            "AND error_message IS NOT NULL)",
            name="ck_analyses_result_status",
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "version",
            name="uq_analyses_document_version",
        ),
    )
    op.create_index(
        op.f("ix_analyses_document_id"),
        "analyses",
        ["document_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_analyses_document_id"), table_name="analyses")
    op.drop_table("analyses")
