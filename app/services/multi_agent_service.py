import hashlib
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
from app.services.pdf_extractor import PdfExtractionError, PdfTextExtractor

_ALLOWED_WORKFLOW_STATES = {"PROCESSING", "ANALYZED", "PENDING_REVIEW"}
_RESULT_KEYS = (
    ("classification", MultiAgentStep.classifier),
    ("extraction", MultiAgentStep.extractor),
    ("compliance", MultiAgentStep.compliance),
    ("reviewer_checklist", MultiAgentStep.reviewer),
)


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

    def run(self, document_id: int, actor: User) -> MultiAgentWorkflowResponse:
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
        except ProviderRequestError as exc:
            self.repository.fail(run.id, actor, "provider_request_failed")
            raise HTTPException(
                status_code=502,
                detail="Um agente não conseguiu acessar o provedor de IA.",
            ) from exc
        except ProviderResponseError as exc:
            self.repository.fail(run.id, actor, "provider_empty_response")
            raise HTTPException(
                status_code=502,
                detail="Um agente recebeu uma resposta vazia do provedor de IA.",
            ) from exc
        except MultiAgentOutputError as exc:
            self.repository.fail(run.id, actor, "invalid_structured_output")
            raise HTTPException(
                status_code=502,
                detail="Um agente retornou dados fora do contrato estruturado.",
            ) from exc
        except GraphRecursionError as exc:
            self.repository.fail(run.id, actor, "graph_recursion_limit")
            raise HTTPException(
                status_code=500,
                detail="O grafo multiagente excedeu o limite de execução.",
            ) from exc
        except ValidationError as exc:
            self.repository.fail(run.id, actor, "invalid_workflow_result")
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
