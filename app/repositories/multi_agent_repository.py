from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.models import Document, MultiAgentRun, User
from app.repositories.audit_repository import AuditLogRepository


class MultiAgentRunRepository:
    def __init__(self, session: Session, audit_repository: AuditLogRepository):
        self.session = session
        self.audit_repository = audit_repository

    def get_or_create(
        self,
        document: Document,
        source_sha256: str,
        provider: str,
        model: str,
        actor: User,
    ) -> MultiAgentRun:
        statement = (
            insert(MultiAgentRun)
            .values(
                id=str(uuid4()),
                document_id=document.id,
                source_sha256=source_sha256,
                provider=provider,
                model=model,
                status="queued",
                results={},
                created_by_user_id=actor.id,
            )
            .on_conflict_do_nothing(
                constraint="uq_multi_agent_runs_document_source"
            )
        )
        self.session.execute(statement)
        self.session.commit()
        run = self.session.scalar(
            select(MultiAgentRun).where(
                MultiAgentRun.document_id == document.id,
                MultiAgentRun.source_sha256 == source_sha256,
            )
        )
        if run is None:
            raise RuntimeError("Could not retrieve the multi-agent run.")
        return run

    def get_by_id(self, run_id: str) -> MultiAgentRun | None:
        return self.session.get(MultiAgentRun, run_id)

    def latest_for_document(self, document_id: int) -> MultiAgentRun | None:
        statement = (
            select(MultiAgentRun)
            .where(MultiAgentRun.document_id == document_id)
            .order_by(MultiAgentRun.created_at.desc(), MultiAgentRun.id.desc())
            .limit(1)
        )
        return self.session.scalar(statement)

    def claim(self, run_id: str, actor: User, stale_after_seconds: int) -> bool:
        run = self.session.scalar(
            select(MultiAgentRun)
            .where(MultiAgentRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None:
            self.session.rollback()
            return False
        if run.status == "succeeded":
            self.session.rollback()
            return False

        stale_before = datetime.now(timezone.utc) - timedelta(
            seconds=stale_after_seconds
        )
        if (
            run.status == "running"
            and run.updated_at.replace(tzinfo=timezone.utc) > stale_before
        ):
            self.session.rollback()
            return False

        event_type = (
            "multi_agent_run_started"
            if run.status == "queued"
            else "multi_agent_run_resumed"
        )
        run.status = "running"
        run.error_code = None
        self.audit_repository.add(
            event_type,
            actor=actor,
            target_type="multi_agent_run",
            target_id=run.id,
            details={"document_id": run.document_id},
        )
        self.session.commit()
        return True

    def results(self, run_id: str) -> dict:
        run = self.get_by_id(run_id)
        if run is None:
            raise RuntimeError("The multi-agent run no longer exists.")
        return dict(run.results or {})

    def begin_step(self, run_id: str, step: str) -> None:
        run = self.session.scalar(
            select(MultiAgentRun)
            .where(MultiAgentRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None or run.status != "running":
            self.session.rollback()
            raise RuntimeError("The multi-agent run is not active.")
        run.current_step = step
        self.session.commit()

    def save_step(
        self,
        run_id: str,
        step: str,
        result_key: str,
        result: dict,
        actor: User,
    ) -> dict:
        run = self.session.scalar(
            select(MultiAgentRun)
            .where(MultiAgentRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None or run.status != "running":
            self.session.rollback()
            raise RuntimeError("The multi-agent run is not active.")

        results = dict(run.results or {})
        existing = results.get(result_key)
        if existing is not None:
            self.session.rollback()
            return results

        results[result_key] = result
        run.results = results
        run.current_step = step
        self.audit_repository.add(
            "multi_agent_step_completed",
            actor=actor,
            target_type="multi_agent_run",
            target_id=run.id,
            details={"document_id": run.document_id, "step": step},
        )
        self.session.commit()
        return results

    def complete(self, run_id: str, actor: User) -> MultiAgentRun:
        run = self.session.scalar(
            select(MultiAgentRun)
            .where(MultiAgentRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None or run.status != "running":
            self.session.rollback()
            raise RuntimeError("The multi-agent run is not active.")
        run.status = "succeeded"
        run.current_step = None
        run.error_code = None
        self.audit_repository.add(
            "multi_agent_run_succeeded",
            actor=actor,
            target_type="multi_agent_run",
            target_id=run.id,
            details={"document_id": run.document_id},
        )
        self.session.commit()
        self.session.refresh(run)
        return run

    def fail(self, run_id: str, actor: User, error_code: str) -> bool:
        run = self.session.scalar(
            select(MultiAgentRun)
            .where(MultiAgentRun.id == run_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None or run.status not in {"queued", "running"}:
            self.session.rollback()
            return False
        run.status = "failed"
        run.error_code = error_code
        self.audit_repository.add(
            "multi_agent_run_failed",
            actor=actor,
            target_type="multi_agent_run",
            target_id=run.id,
            details={
                "document_id": run.document_id,
                "current_step": run.current_step,
                "reason_code": error_code,
            },
        )
        self.session.commit()
        return True
