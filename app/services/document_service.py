from fastapi import HTTPException
from app.domain.models import Document, User
from app.domain.schemas import DocumentCreate, HumanReview
from app.repositories.document_repository import DocumentRepository


class DocumentService:
    def __init__(self, repository: DocumentRepository):
        self.repository = repository

    def create(
        self,
        payload: DocumentCreate,
        actor: User,
        original_filename: str | None = None,
        storage_name: str | None = None,
    ):
        return self.repository.create(Document(
            title=payload.title, document_type=payload.document_type.value,
            status="pending_review", original_filename=original_filename, storage_name=storage_name,
        ), actor, "document_uploaded" if storage_name is not None else "document_created")

    def get(self, document_id: int):
        document = self.repository.get(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        return document

    def review(self, document_id: int, payload: HumanReview, reviewer: User):
        self.get(document_id)
        if not self.repository.record_review(document_id, payload.approved, reviewer, payload.comments):
            raise HTTPException(status_code=409, detail="Documento já revisado; a decisão não pode ser sobrescrita.")
        return self.get(document_id)
