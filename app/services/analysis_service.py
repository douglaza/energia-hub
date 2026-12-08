import hashlib
import re
from decimal import Decimal
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

from app.domain.models import User
from app.domain.schemas import AnalysisResult
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.document_repository import DocumentRepository
from app.services.llm_provider import (
    ProviderRequestError,
    ProviderResponseError,
    StructuredOutputProvider,
)
from app.services.pdf_extractor import ExtractedPdfText, PdfExtractionError, PdfTextExtractor
from app.services.observability import (
    DOCUMENTS_PROCESSED,
    observe_analysis_duration,
    trace_span,
    traced,
)


_BRL_AMOUNT_PATTERN = re.compile(
    r"R\$\s*(-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,2})?)(?!\d|[.,]\d)",
    re.IGNORECASE,
)


def _unambiguous_brl_value(text: str) -> float | None:
    amounts = {
        Decimal(match.replace(".", "").replace(",", "."))
        for match in _BRL_AMOUNT_PATTERN.findall(text)
    }
    if len(amounts) != 1:
        return None
    return float(next(iter(amounts)))


class AnalysisService:
    def __init__(
        self,
        document_repository: DocumentRepository,
        analysis_repository: AnalysisRepository,
        upload_dir: Path,
        extractor: PdfTextExtractor,
        provider: StructuredOutputProvider | None,
    ):
        self.document_repository = document_repository
        self.analysis_repository = analysis_repository
        self.upload_dir = upload_dir
        self.extractor = extractor
        self.provider = provider

    @observe_analysis_duration
    @traced("document.analysis")
    def analyze(self, document_id: int, actor: User):
        document = self.document_repository.get(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        if document.storage_name is None:
            raise HTTPException(
                status_code=409,
                detail="A análise exige um documento com PDF enviado.",
            )
        if (
            document.status != "pending_review"
            or document.workflow_state not in {"PROCESSING", "ANALYZED"}
        ):
            raise HTTPException(
                status_code=409,
                detail="A análise só pode ser solicitada em PROCESSING ou ANALYZED.",
            )
        requested_workflow_state = document.workflow_state

        source_path = self.upload_dir / document.storage_name
        try:
            pdf_content = source_path.read_bytes()
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Arquivo PDF não encontrado.") from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail="Não foi possível ler o arquivo PDF.") from exc

        source_sha256 = hashlib.sha256(pdf_content).hexdigest()
        provider_name = self.provider.name if self.provider is not None else "disabled"
        model_name = self.provider.model if self.provider is not None else None
        analysis = self.analysis_repository.start(
            document_id,
            source_sha256,
            provider_name,
            model_name,
            actor,
        )
        if analysis is None:
            raise HTTPException(
                status_code=409,
                detail="O documento mudou de estado; recarregue antes de solicitar a análise.",
            )

        if self.provider is None:
            self._record_failure(
                analysis.id,
                actor,
                "provider_not_configured",
                "Configure LLM_PROVIDER e as credenciais do provedor antes de analisar.",
                extraction_method="not_started",
            )
            raise HTTPException(
                status_code=503,
                detail="O provedor de IA não está configurado.",
            )

        try:
            extraction = self.extractor.extract(pdf_content)
        except PdfExtractionError as exc:
            self._record_failure(
                analysis.id,
                actor,
                exc.code,
                exc.message,
                extraction_method=exc.extraction_method,
                ocr_pages=exc.ocr_pages,
            )
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        try:
            response_text = self.provider.generate(document.document_type, extraction.text)
        except ProviderRequestError as exc:
            self._record_failure(
                analysis.id,
                actor,
                "provider_request_failed",
                "O provedor de IA não respondeu à solicitação.",
                extraction_method=extraction.extraction_method,
                ocr_pages=extraction.ocr_pages,
            )
            raise HTTPException(
                status_code=502,
                detail="O provedor de IA não respondeu à solicitação.",
            ) from exc
        except ProviderResponseError as exc:
            self._record_failure(
                analysis.id,
                actor,
                "provider_empty_response",
                "O provedor de IA retornou uma resposta vazia.",
                extraction_method=extraction.extraction_method,
                ocr_pages=extraction.ocr_pages,
            )
            raise HTTPException(
                status_code=502,
                detail="O provedor de IA retornou uma resposta vazia.",
            ) from exc

        try:
            with trace_span("analysis.output_validation"):
                result = AnalysisResult.model_validate_json(response_text)
        except ValidationError as exc:
            message = "A resposta do modelo não corresponde ao formato de análise esperado."
            self._record_failure(
                analysis.id,
                actor,
                "invalid_structured_output",
                message,
                extraction_method=extraction.extraction_method,
                ocr_pages=extraction.ocr_pages,
            )
            raise HTTPException(status_code=502, detail=message) from exc

        if result.value is None:
            explicit_value = _unambiguous_brl_value(extraction.text)
            if explicit_value is not None:
                result = result.model_copy(update={"value": explicit_value})

        completed_analysis = self.analysis_repository.complete(
            analysis.id,
            actor,
            result.model_dump(mode="json"),
            extraction.extraction_method,
            extraction.ocr_pages,
            ("PROCESSING", "ANALYZED")
            if requested_workflow_state == "PROCESSING"
            else None,
        )
        if completed_analysis is None:
            DOCUMENTS_PROCESSED.labels(
                workflow="analysis",
                outcome="failed",
            ).inc()
            raise HTTPException(
                status_code=409,
                detail="O documento mudou de estado durante a análise; o resultado não foi aplicado.",
            )
        DOCUMENTS_PROCESSED.labels(
            workflow="analysis",
            outcome="succeeded",
        ).inc()
        return completed_analysis

    def list_analyses(self, document_id: int):
        if self.document_repository.get(document_id) is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        return self.analysis_repository.list_for_document(document_id)

    def _record_failure(
        self,
        analysis_id: int,
        actor: User,
        error_code: str,
        error_message: str,
        extraction_method: str | None = None,
        ocr_pages: list[int] | None = None,
    ) -> None:
        if not self.analysis_repository.fail(
            analysis_id,
            actor,
            error_code,
            error_message,
            extraction_method,
            ocr_pages,
        ):
            raise RuntimeError("Não foi possível persistir o erro da análise.")
        DOCUMENTS_PROCESSED.labels(
            workflow="analysis",
            outcome="failed",
        ).inc()
