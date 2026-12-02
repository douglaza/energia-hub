from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.models import Analysis, Document, User
from app.repositories.audit_repository import AuditLogRepository


class AnalysisRepository:
    def __init__(self, session: Session, audit_repository: AuditLogRepository):
        self.session = session
        self.audit_repository = audit_repository

    def start(
        self,
        document_id: int,
        source_sha256: str,
        provider: str,
        model: str | None,
        actor: User,
    ) -> Analysis | None:
        document = self.session.scalar(
            select(Document)
            .where(Document.id == document_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            document is None
            or document.status != "pending_review"
            or document.workflow_state not in {"PROCESSING", "ANALYZED"}
        ):
            self.session.rollback()
            return None

        latest_version = self.session.scalar(
            select(func.max(Analysis.version)).where(Analysis.document_id == document_id)
        )
        analysis = Analysis(
            document_id=document_id,
            version=(latest_version or 0) + 1,
            status="processing",
            source_sha256=source_sha256,
            provider=provider,
            model=model,
            extraction_method="not_started",
            ocr_pages=[],
        )
        self.session.add(analysis)
        self.session.flush()
        self.audit_repository.add(
            "analysis_requested",
            actor=actor,
            target_type="analysis",
            target_id=analysis.id,
            details={
                "document_id": document_id,
                "version": analysis.version,
                "provider": provider,
                "model": model,
                "source_sha256": source_sha256,
            },
        )
        self.session.commit()
        return analysis

    def fail(
        self,
        analysis_id: int,
        actor: User,
        error_code: str,
        error_message: str,
        extraction_method: str | None = None,
        ocr_pages: list[int] | None = None,
    ) -> bool:
        analysis = self.session.get(Analysis, analysis_id)
        if analysis is None:
            self.session.rollback()
            return False
        self.session.scalar(
            select(Document)
            .where(Document.id == analysis.document_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        analysis = self.session.scalar(
            select(Analysis)
            .where(Analysis.id == analysis_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if analysis is None or analysis.status != "processing":
            self.session.rollback()
            return False

        analysis.status = "failed"
        analysis.error_code = error_code
        analysis.error_message = error_message
        if extraction_method is not None:
            analysis.extraction_method = extraction_method
        if ocr_pages is not None:
            analysis.ocr_pages = ocr_pages
        self.audit_repository.add(
            "analysis_failed",
            actor=actor,
            target_type="analysis",
            target_id=analysis.id,
            details={
                "document_id": analysis.document_id,
                "version": analysis.version,
                "error_code": error_code,
            },
        )
        self.session.commit()
        return True

    def complete(
        self,
        analysis_id: int,
        actor: User,
        result: dict[str, Any],
        extraction_method: str,
        ocr_pages: list[int],
        workflow_transition: tuple[str, str] | None,
    ) -> Analysis | None:
        initial = self.session.get(Analysis, analysis_id)
        if initial is None:
            self.session.rollback()
            return None
        document = self.session.scalar(
            select(Document)
            .where(Document.id == initial.document_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        analysis = self.session.scalar(
            select(Analysis)
            .where(Analysis.id == analysis_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if analysis is None or analysis.status != "processing":
            self.session.rollback()
            return None
        if (
            document is None
            or document.status != "pending_review"
            or document.workflow_state not in {"PROCESSING", "ANALYZED", "PENDING_REVIEW"}
        ):
            analysis.status = "failed"
            analysis.error_code = "document_state_changed"
            analysis.error_message = "O documento mudou de estado antes da conclusão da análise."
            self.audit_repository.add(
                "analysis_failed",
                actor=actor,
                target_type="analysis",
                target_id=analysis.id,
                details={
                    "document_id": analysis.document_id,
                    "version": analysis.version,
                    "error_code": analysis.error_code,
                },
            )
            self.session.commit()
            return None

        analysis.status = "succeeded"
        analysis.result = result
        analysis.extraction_method = extraction_method
        analysis.ocr_pages = ocr_pages
        previous_workflow_state = document.workflow_state
        if (
            workflow_transition is not None
            and document.workflow_state == workflow_transition[0]
        ):
            document.workflow_state = workflow_transition[1]
        if previous_workflow_state != document.workflow_state:
            self.audit_repository.add(
                "workflow_transitioned",
                actor=actor,
                target_type="document",
                target_id=document.id,
                details={
                    "from_state": previous_workflow_state,
                    "to_state": document.workflow_state,
                    "trigger": "analysis_succeeded",
                },
            )
        self.audit_repository.add(
            "analysis_succeeded",
            actor=actor,
            target_type="analysis",
            target_id=analysis.id,
            details={
                "document_id": analysis.document_id,
                "version": analysis.version,
                "provider": analysis.provider,
                "model": analysis.model,
                "source_sha256": analysis.source_sha256,
                "extraction_method": extraction_method,
                "ocr_pages": ocr_pages,
                "from_state": previous_workflow_state,
                "to_state": document.workflow_state,
            },
        )
        self.session.commit()
        self.session.refresh(analysis)
        return analysis

    def list_for_document(self, document_id: int) -> list[Analysis]:
        statement = (
            select(Analysis)
            .where(Analysis.document_id == document_id)
            .order_by(Analysis.version.desc())
        )
        return list(self.session.scalars(statement).all())
