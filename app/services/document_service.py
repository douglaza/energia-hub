from fastapi import HTTPException
from app.domain.models import Document, User
from app.domain.schemas import DocumentCreate, HumanReview, UserRole, WorkflowState
from app.repositories.document_repository import DocumentRepository


class DocumentService:
    allowed_workflow_transitions = {
        WorkflowState.NEW: {WorkflowState.PROCESSING},
        WorkflowState.PROCESSING: {WorkflowState.ANALYZED},
        WorkflowState.ANALYZED: {WorkflowState.PENDING_REVIEW},
        WorkflowState.APPROVED: {WorkflowState.ARCHIVED},
        WorkflowState.PENDING_REVIEW: set(),
        WorkflowState.REJECTED: set(),
        WorkflowState.ARCHIVED: set(),
    }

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
            status="pending_review", workflow_state=WorkflowState.NEW.value,
            original_filename=original_filename, storage_name=storage_name,
        ), actor, "document_uploaded" if storage_name is not None else "document_created")

    def list(
        self,
        status: str | None,
        workflow_state: str | None,
        offset: int,
        limit: int,
    ):
        return self.repository.list(status, workflow_state, offset, limit)

    def get(self, document_id: int):
        document = self.repository.get(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado.")
        return document

    def transition_workflow(
        self, document_id: int, target_state: WorkflowState, actor: User
    ):
        document = self.get(document_id)
        current_state = WorkflowState(document.workflow_state)
        allowed_targets = self.allowed_workflow_transitions[current_state]
        if target_state in {WorkflowState.APPROVED, WorkflowState.REJECTED}:
            raise HTTPException(
                status_code=409,
                detail="A aprovação ou rejeição exige uma decisão humana em /review.",
            )
        if target_state not in allowed_targets:
            raise HTTPException(
                status_code=409,
                detail=f"Transição de {current_state.value} para {target_state.value} inválida.",
            )
        if (
            target_state == WorkflowState.ARCHIVED
            and UserRole(actor.role) not in {UserRole.admin, UserRole.supervisor}
        ):
            raise HTTPException(status_code=403, detail="Somente Admin ou Supervisor podem arquivar.")
        if not self.repository.transition_workflow(
            document_id,
            current_state.value,
            target_state.value,
            actor,
        ):
            raise HTTPException(
                status_code=409,
                detail="O workflow mudou em outra operação; recarregue o documento.",
            )
        return self.get(document_id)

    def review(self, document_id: int, payload: HumanReview, reviewer: User):
        document = self.get(document_id)
        if document.workflow_state != WorkflowState.PENDING_REVIEW.value:
            raise HTTPException(
                status_code=409,
                detail="O documento precisa estar em PENDING_REVIEW antes da decisão humana.",
            )
        if not self.repository.record_review(document_id, payload.approved, reviewer, payload.comments):
            raise HTTPException(status_code=409, detail="Documento já revisado; a decisão não pode ser sobrescrita.")
        return self.get(document_id)
