import hashlib
import logging
from pathlib import Path

import psycopg
from fastapi import HTTPException
from langgraph.errors import GraphRecursionError
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.domain.models import Document, MultiAgentRun, User
from app.domain.schemas import (
    ComplianceAssessment,
    DocumentClassification,
    ExtractedEntities,
    HumanReviewerChecklist,
    MultiAgentOutputs,
    MultiAgentRunStatus,
    MultiAgentStep,
    MultiAgentWorkflowResponse,
)
from app.repositories.multi_agent_repository import MultiAgentRunRepository
from app.services.llm_provider import ProviderRequestError, ProviderResponseError
from app.services.multi_agent_provider import MultiAgentOutputError
from app.services.observability import (
    DOCUMENTS_PROCESSED,
    MULTI_AGENT_RUNS,
    traced,
)
from app.services.pdf_extractor import PdfExtractionError, PdfTextExtractor

_ALLOWED_WORKFLOW_STATES = {"PROCESSING", "ANALYZED", "PENDING_REVIEW"}
_RESULT_KEYS = (
    ("classification", MultiAgentStep.classifier),
    ("extraction", MultiAgentStep.extractor),
    ("compliance", MultiAgentStep.compliance),
    ("reviewer_checklist", MultiAgentStep.reviewer),
)
logger = logging.getLogger(__name__)


class MultiAgentWorkflowService:
    def __init__(
        self,
        repository: MultiAgentRunRepository,
        upload_dir: Path,
        extractor: PdfTextExtractor,
        graph,
        provider_name: str,
        model_name: str,
        stale_after_seconds: int,
    ):
        self.repository = repository
        self.upload_dir = upload_dir
        self.extractor = extractor
        self.graph = graph
        self.provider_name = provider_name
        self.model_name = model_name
        self.stale_after_seconds = stale_after_seconds

    def enqueue(
        self,
        document_id: int,
        actor: User,
    ) -> MultiAgentWorkflowResponse:
        if self.graph is None:
            raise HTTPException(
                status_code=503,
                detail="O workflow multiagente está desabilitado.",
            )

        document = self.repository.session.get(Document, document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        if document.storage_name is None:
            raise HTTPException(
                status_code=409,
                detail="O workflow multiagente exige um PDF enviado.",
            )
        if (
            document.status != "pending_review"
            or document.workflow_state not in _ALLOWED_WORKFLOW_STATES
        ):
            raise HTTPException(
                status_code=409,
                detail="O workflow multiagente exige documento pendente em processamento ou revisão.",
            )

        source_path = self.upload_dir / document.storage_name
        try:
            pdf_content = source_path.read_bytes()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Arquivo PDF não encontrado.") from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail="Não foi possível ler o arquivo PDF.") from exc

        run = self.repository.get_or_create(
            document,
            hashlib.sha256(pdf_content).hexdigest(),
            self.provider_name,
            self.model_name,
            actor,
        )
        return self._response(run)

    @traced("document.multi_agent_run")
    def run(
        self,
        document_id: int,
        actor: User,
        expected_run_id: str | None = None,
    ) -> MultiAgentWorkflowResponse:
        if self.graph is None:
            raise HTTPException(
                status_code=503,
                detail="O workflow multiagente está desabilitado.",
            )

        document = self.repository.session.get(Document, document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        if document.storage_name is None:
            raise HTTPException(
                status_code=409,
                detail="O workflow multiagente exige um PDF enviado.",
            )
        if (
            document.status != "pending_review"
            or document.workflow_state not in _ALLOWED_WORKFLOW_STATES
        ):
            raise HTTPException(
                status_code=409,
                detail="O workflow multiagente exige documento pendente em processamento ou revisão.",
            )

        source_path = self.upload_dir / document.storage_name
        try:
            pdf_content = source_path.read_bytes()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Arquivo PDF não encontrado.") from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail="Não foi possível ler o arquivo PDF.") from exc

        source_sha256 = hashlib.sha256(pdf_content).hexdigest()
        if expected_run_id is not None:
            expected_run = self.repository.get_by_id(expected_run_id)
            if (
                expected_run is None
                or expected_run.document_id != document.id
                or expected_run.source_sha256 != source_sha256
            ):
                raise HTTPException(
                    status_code=409,
                    detail="O documento mudou antes do início da execução multiagente.",
                )
        try:
            extraction = self.extractor.extract(pdf_content)
        except PdfExtractionError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        run = self.repository.get_or_create(
            document,
            source_sha256,
            self.provider_name,
            self.model_name,
            actor,
        )
        if run.status == "succeeded":
            return self._response(run)
        if not self.repository.claim(
            run.id,
            actor,
            self.stale_after_seconds,
        ):
            refreshed = self.repository.get_by_id(run.id)
            if refreshed is not None and refreshed.status == "succeeded":
                return self._response(refreshed)
            raise HTTPException(
                status_code=409,
                detail=(
                    "Este workflow já está em execução. Se a execução foi interrompida, "
                    "tente novamente após o período de expiração do bloqueio."
                ),
            )

        try:
            self.graph.invoke(
                {
                    "run_id": run.id,
                    "document_id": document.id,
                    "source_sha256": source_sha256,
                    "document_type": document.document_type,
                },
                {"configurable": {"thread_id": run.id}},
                context={
                    "document_text": extraction.text,
                    "repository": self.repository,
                    "actor": actor,
                },
            )
            completed = self.repository.complete(run.id, actor)
            DOCUMENTS_PROCESSED.labels(
                workflow="multi_agent",
                outcome="succeeded",
            ).inc()
            MULTI_AGENT_RUNS.labels(outcome="succeeded").inc()
        except ProviderRequestError as exc:
            self._record_failure(run.id, actor, "provider_request_failed")
            raise HTTPException(
                status_code=502,
                detail="Um agente não conseguiu acessar o provedor de IA.",
            ) from exc
        except ProviderResponseError as exc:
            self._record_failure(run.id, actor, "provider_empty_response")
            raise HTTPException(
                status_code=502,
                detail="Um agente recebeu uma resposta vazia do provedor de IA.",
            ) from exc
        except MultiAgentOutputError as exc:
            self._record_failure(run.id, actor, "invalid_structured_output")
            raise HTTPException(
                status_code=502,
                detail="Um agente retornou dados fora do contrato estruturado.",
            ) from exc
        except GraphRecursionError as exc:
            self._record_failure(run.id, actor, "graph_recursion_limit")
            raise HTTPException(
                status_code=500,
                detail="O grafo multiagente excedeu o limite de execução.",
            ) from exc
        except ValidationError as exc:
            self._record_failure(run.id, actor, "invalid_workflow_result")
            raise HTTPException(
                status_code=502,
                detail="Os resultados multiagente não correspondem ao contrato esperado.",
            ) from exc
        except (SQLAlchemyError, psycopg.Error) as exc:
            self.repository.session.rollback()
            raise HTTPException(
                status_code=500,
                detail="Não foi possível persistir o estado do workflow multiagente.",
            ) from exc

        return self._response(completed)

    def _record_failure(self, run_id: str, actor: User, error_code: str) -> None:
        if self.repository.fail(run_id, actor, error_code):
            DOCUMENTS_PROCESSED.labels(
                workflow="multi_agent",
                outcome="failed",
            ).inc()
            MULTI_AGENT_RUNS.labels(outcome="failed").inc()

    def run_in_background(
        self,
        document_id: int,
        run_id: str,
        actor: User,
    ) -> None:
        try:
            self.run(document_id, actor, expected_run_id=run_id)
        except HTTPException as exc:
            self.repository.session.rollback()
            run = self.repository.get_by_id(run_id)
            if exc.status_code == 409 and run is not None and run.status == "running":
                logger.info("Multi-agent run was not started because it is already active.")
                return
            self._record_failure(run_id, actor, "background_precondition_failed")
            logger.warning(
                "Multi-agent background run stopped with HTTP status %s.",
                exc.status_code,
            )
        except Exception as exc:
            self.repository.session.rollback()
            self._record_failure(run_id, actor, "internal_workflow_error")
            logger.error(
                "Multi-agent background run failed with %s.",
                type(exc).__name__,
            )

    def get_latest(
        self,
        document_id: int,
    ) -> MultiAgentWorkflowResponse:
        if self.repository.session.get(Document, document_id) is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        run = self.repository.latest_for_document(document_id)
        if run is None:
            raise HTTPException(
                status_code=404,
                detail="Ainda não existe uma execução multiagente para este documento.",
            )
        return self._response(run)

    @staticmethod
    def _response(run: MultiAgentRun) -> MultiAgentWorkflowResponse:
        results = run.results or {}
        outputs = MultiAgentOutputs(
            classification=(
                DocumentClassification.model_validate(results["classification"])
                if "classification" in results else None
            ),
            extraction=(
                ExtractedEntities.model_validate(results["extraction"])
                if "extraction" in results else None
            ),
            compliance=(
                ComplianceAssessment.model_validate(results["compliance"])
                if "compliance" in results else None
            ),
            reviewer_checklist=(
                HumanReviewerChecklist.model_validate(results["reviewer_checklist"])
                if "reviewer_checklist" in results else None
            ),
        )
        completed_steps = [
            step
            for result_key, step in _RESULT_KEYS
            if result_key in results
        ]
        return MultiAgentWorkflowResponse(
            run_id=run.id,
            document_id=run.document_id,
            source_sha256=run.source_sha256,
            status=MultiAgentRunStatus(run.status),
            current_step=(
                MultiAgentStep(run.current_step) if run.current_step else None
            ),
            completed_steps=completed_steps,
            outputs=outputs,
            error_code=run.error_code,
            created_at=run.created_at,
            updated_at=run.updated_at,
        )
