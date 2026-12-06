import hashlib
import re
from pathlib import Path

from agno.exceptions import EmbeddingError, ModelAuthenticationError, ModelProviderError
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.domain.models import User
from app.domain.schemas import RagIndexResponse, RagQueryResponse, RagSource
from app.repositories.audit_repository import AuditLogRepository
from app.repositories.rag_repository import RagChunkInput, RagRepository
from app.services.pdf_extractor import PdfExtractionError, PdfTextExtractor
from app.services.rag_provider import EmbeddingProvider, RagAnswerProvider

_CHUNK_SIZE = 1200
_CHUNK_OVERLAP = 160
_MAX_INDEXED_CHUNKS = 200
_INSUFFICIENT_EVIDENCE = (
    "Não encontrei evidências suficientes nos PDFs indexados para responder."
)


def _chunk_text(text: str) -> list[str]:
    normalized = re.sub(r"\s+", " ", text).strip()
    chunks = []
    start = 0
    while start < len(normalized):
        end = min(start + _CHUNK_SIZE, len(normalized))
        if end < len(normalized):
            boundary = normalized.rfind(" ", start + _CHUNK_SIZE // 2, end)
            if boundary > start:
                end = boundary
        chunk = normalized[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(normalized):
            break
        start = max(start + 1, end - _CHUNK_OVERLAP)
        while start < len(normalized) and normalized[start].isspace():
            start += 1
    return chunks


class RagService:
    def __init__(
        self,
        repository: RagRepository,
        audit_repository: AuditLogRepository,
        upload_dir: Path,
        extractor: PdfTextExtractor,
        embedding_provider: EmbeddingProvider | None,
        answer_provider: RagAnswerProvider | None,
        max_results: int,
        minimum_similarity: float,
    ):
        self.repository = repository
        self.audit_repository = audit_repository
        self.upload_dir = upload_dir
        self.extractor = extractor
        self.embedding_provider = embedding_provider
        self.answer_provider = answer_provider
        self.max_results = max_results
        self.minimum_similarity = minimum_similarity

    def index_document(self, document_id: int, actor: User) -> RagIndexResponse:
        if self.embedding_provider is None:
            raise HTTPException(
                status_code=503,
                detail="O serviço de embeddings do RAG não está habilitado.",
            )

        document = self.repository.get_document(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        if document.storage_name is None:
            raise HTTPException(
                status_code=409,
                detail="A indexação exige um documento com PDF enviado.",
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
            self._record_index_failure(document_id, actor, exc.code)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        chunk_metadata: list[tuple[int, int, str]] = []
        for page in extraction.pages:
            for chunk_index, content in enumerate(_chunk_text(page.text)):
                chunk_metadata.append((page.page_number, chunk_index, content))
        if not chunk_metadata:
            self._record_index_failure(document_id, actor, "empty_extraction")
            raise HTTPException(status_code=422, detail="Não foi possível extrair texto do PDF.")
        if len(chunk_metadata) > _MAX_INDEXED_CHUNKS:
            self._record_index_failure(document_id, actor, "chunk_limit_exceeded")
            raise HTTPException(
                status_code=413,
                detail=f"O PDF excede o limite de {_MAX_INDEXED_CHUNKS} trechos indexáveis.",
            )

        try:
            embeddings = self.embedding_provider.embed([
                content for _, _, content in chunk_metadata
            ])
        except EmbeddingError as exc:
            self._record_index_failure(document_id, actor, "embedding_failed")
            raise HTTPException(
                status_code=502,
                detail="O provedor de embeddings não conseguiu processar o PDF.",
            ) from exc
        if len(embeddings) != len(chunk_metadata):
            self._record_index_failure(document_id, actor, "invalid_embedding_response")
            raise HTTPException(
                status_code=502,
                detail="O provedor retornou uma quantidade inválida de embeddings.",
            )
        chunk_records = [
            RagChunkInput(
                page_number=page_number,
                chunk_index=chunk_index,
                content=content,
                embedding=embedding,
            )
            for (page_number, chunk_index, content), embedding
            in zip(chunk_metadata, embeddings, strict=True)
        ]

        try:
            self.repository.replace_document_chunks(
                document_id,
                source_sha256,
                self.embedding_provider.provider_name,
                self.embedding_provider.model_id,
                chunk_records,
            )
        except SQLAlchemyError as exc:
            self._record_index_failure(document_id, actor, "database_write_failed")
            raise HTTPException(
                status_code=500,
                detail="Não foi possível persistir os trechos vetoriais no PostgreSQL.",
            ) from exc

        self.audit_repository.add(
            "rag_indexed",
            actor=actor,
            target_type="document",
            target_id=document_id,
            details={"chunk_count": len(chunk_records)},
        )
        self.audit_repository.session.commit()
        return RagIndexResponse(
            document_id=document_id,
            chunks_indexed=len(chunk_records),
            source_sha256=source_sha256,
        )

    def query(self, question: str, actor: User) -> RagQueryResponse:
        if self.embedding_provider is None:
            raise HTTPException(
                status_code=503,
                detail="O serviço de embeddings do RAG não está habilitado.",
            )
        if self.answer_provider is None:
            raise HTTPException(
                status_code=503,
                detail="O provedor de IA não está configurado.",
            )

        try:
            query_embeddings = self.embedding_provider.embed([question])
            if len(query_embeddings) != 1:
                raise EmbeddingError("Embedding provider returned an invalid response.")
            retrieved = self.repository.search(
                query_embeddings[0],
                self.embedding_provider.provider_name,
                self.embedding_provider.model_id,
                self.minimum_similarity,
                self.max_results,
            )
        except EmbeddingError as exc:
            self._record_query_failure(actor, "embedding_failed")
            raise HTTPException(
                status_code=502,
                detail="O provedor de embeddings não respondeu à consulta.",
            ) from exc
        except SQLAlchemyError as exc:
            self.repository.session.rollback()
            self._record_query_failure(actor, "database_search_failed")
            raise HTTPException(
                status_code=500,
                detail="A busca vetorial no PostgreSQL falhou.",
            ) from exc

        sources = [
            RagSource(
                reference=f"S{index}",
                document_id=chunk.document_id,
                title=chunk.title,
                page_number=chunk.page_number,
                excerpt=chunk.content,
                similarity=chunk.similarity,
            )
            for index, chunk in enumerate(retrieved, start=1)
        ]
        if not retrieved:
            answer = _INSUFFICIENT_EVIDENCE
        else:
            try:
                answer = self.answer_provider.answer(
                    question,
                    [
                        (f"[S{index}]", chunk.content)
                        for index, chunk in enumerate(retrieved, start=1)
                    ],
                )
            except (ModelAuthenticationError, ModelProviderError) as exc:
                self._record_query_failure(actor, "llm_request_failed")
                raise HTTPException(
                    status_code=502,
                    detail="O provedor de IA não respondeu à consulta RAG.",
                ) from exc
            if not answer.strip():
                self._record_query_failure(actor, "empty_llm_response")
                raise HTTPException(
                    status_code=502,
                    detail="O agente RAG retornou uma resposta vazia.",
                )

        try:
            response = RagQueryResponse(answer=answer, sources=sources)
        except ValidationError as exc:
            self._record_query_failure(actor, "invalid_rag_response")
            raise HTTPException(
                status_code=502,
                detail="O agente RAG retornou uma resposta fora do formato permitido.",
            ) from exc

        self.audit_repository.add(
            "rag_query",
            actor=actor,
            target_type="knowledge_base",
            target_id="uploaded_documents",
            details={"source_count": len(sources)},
        )
        self.audit_repository.session.commit()
        return response

    def _record_index_failure(
        self,
        document_id: int,
        actor: User,
        reason_code: str,
    ) -> None:
        self._record_failure(
            "rag_index_failed",
            actor,
            "document",
            document_id,
            reason_code,
        )

    def _record_query_failure(self, actor: User, reason_code: str) -> None:
        self._record_failure(
            "rag_query_failed",
            actor,
            "knowledge_base",
            "uploaded_documents",
            reason_code,
        )

    def _record_failure(
        self,
        event_type: str,
        actor: User,
        target_type: str,
        target_id: int | str,
        reason_code: str,
    ) -> None:
        self.audit_repository.session.rollback()
        self.audit_repository.add(
            event_type,
            actor=actor,
            target_type=target_type,
            target_id=target_id,
            details={"reason_code": reason_code},
        )
        self.audit_repository.session.commit()
