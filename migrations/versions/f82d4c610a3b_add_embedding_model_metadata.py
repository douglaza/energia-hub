"""record the embedding model used for document chunks

Revision ID: f82d4c610a3b
Revises: e47b19d2a6c1
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f82d4c610a3b"
down_revision: Union[str, Sequence[str], None] = "e47b19d2a6c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column(
            "embedding_provider",
            sa.String(length=32),
            server_default="legacy",
            nullable=False,
        ),
    )
    op.add_column(
        "document_chunks",
        sa.Column(
            "embedding_model",
            sa.String(length=200),
            server_default="legacy",
            nullable=False,
        ),
    )
    op.alter_column("document_chunks", "embedding_provider", server_default=None)
    op.alter_column("document_chunks", "embedding_model", server_default=None)


def downgrade() -> None:
    op.drop_column("document_chunks", "embedding_model")
    op.drop_column("document_chunks", "embedding_provider")
