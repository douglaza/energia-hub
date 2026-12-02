"""add document workflow state

Revision ID: 8d21f6c4a790
Revises: 3c4a8f2d91b7
Create Date: 2026-12-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8d21f6c4a790"
down_revision: Union[str, Sequence[str], None] = "3c4a8f2d91b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("workflow_state", sa.String(length=30), nullable=True),
    )
    op.execute(
        """
        UPDATE documents
        SET workflow_state = CASE status
            WHEN 'approved' THEN 'APPROVED'
            WHEN 'rejected' THEN 'REJECTED'
            ELSE 'PENDING_REVIEW'
        END
        """
    )
    op.alter_column("documents", "workflow_state", nullable=False)
    op.create_check_constraint(
        "ck_documents_workflow_state",
        "documents",
        "workflow_state IN ('NEW', 'PROCESSING', 'ANALYZED', "
        "'PENDING_REVIEW', 'APPROVED', 'ARCHIVED', 'REJECTED')",
    )
    op.create_index(
        op.f("ix_documents_workflow_state"),
        "documents",
        ["workflow_state"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_documents_workflow_state"), table_name="documents")
    op.drop_constraint("ck_documents_workflow_state", "documents", type_="check")
    op.drop_column("documents", "workflow_state")
