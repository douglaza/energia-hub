from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.domain.models import Document, DocumentChunk


@dataclass
class RagChunkInput:
    page_number: int
    chunk_index: int
    content: str
    embedding: list[float]


@dataclass(frozen=True)
class RetrievedChunk:
    document_id: int
    title: str
    page_number: int
    content: str
    similarity: float


class RagRepository:
    def __init__(self, session: Session):
        self.session = session

    def get_document(self, document_id: int) -> Document | None:
        return self.session.get(Document, document_id)

    def replace_document_chunks(
        self,
        document_id: int,
        source_sha256: str,
        embedding_provider: str,
        embedding_model: str,
        chunks: list[RagChunkInput],
    ) -> None:
        try:
            self.session.execute(
                delete(DocumentChunk).where(DocumentChunk.document_id == document_id)
            )
            self.session.add_all([
                DocumentChunk(
                    document_id=document_id,
                    source_sha256=source_sha256,
                    embedding_provider=embedding_provider,
                    embedding_model=embedding_model,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    embedding=chunk.embedding,
                )
                for chunk in chunks
            ])
            self.session.commit()
        except SQLAlchemyError:
            self.session.rollback()
            raise

    def search(
        self,
        query_embedding: list[float],
        embedding_provider: str,
        embedding_model: str,
        minimum_similarity: float,
        limit: int,
    ) -> list[RetrievedChunk]:
        distance = DocumentChunk.embedding.cosine_distance(query_embedding)
        statement = (
            select(DocumentChunk, Document.title, distance.label("distance"))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.embedding_provider == embedding_provider,
                DocumentChunk.embedding_model == embedding_model,
            )
            .where(distance <= 1 - minimum_similarity)
            .order_by(distance, DocumentChunk.id)
            .limit(limit)
        )
        return [
            RetrievedChunk(
                document_id=chunk.document_id,
                title=title,
                page_number=chunk.page_number,
                content=chunk.content,
                similarity=max(-1.0, min(1.0, 1.0 - float(distance_value))),
            )
            for chunk, title, distance_value in self.session.execute(statement)
        ]
