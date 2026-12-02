from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.domain.models import Document, Review, User
from app.repositories.audit_repository import AuditLogRepository


class DocumentRepository:
    def __init__(self, session: Session, audit_repository: AuditLogRepository):
        self.session = session
        self.audit_repository = audit_repository

    def create(self, document: Document, actor: User, event_type: str) -> Document:
        self.session.add(document)
        self.session.flush()
        self.audit_repository.add(
            event_type,
            actor=actor,
            target_type="document",
            target_id=document.id,
        )
        self.session.commit()
        self.session.refresh(document)
        return document

    def get(self, document_id: int) -> Document | None:
        return self.session.get(Document, document_id)

    def list(self, status: str | None, offset: int, limit: int):
        statement = select(Document).order_by(Document.id.desc()).offset(offset).limit(limit)
        if status is not None:
            statement = statement.where(Document.status == status)
        return self.session.scalars(statement).all()

    def record_review(
        self, document_id: int, approved: bool, reviewer: User, comments: str | None
    ) -> bool:
        result = self.session.execute(update(Document).where(
            Document.id == document_id, Document.status == "pending_review"
        ).values(status="approved" if approved else "rejected").returning(Document.id))
        if result.scalar_one_or_none() is None:
            self.session.rollback()
            return False
        self.session.add(Review(
            document_id=document_id,
            reviewer_user_id=reviewer.id,
            approved=approved,
            reviewer=reviewer.username,
            comments=comments,
        ))
        self.audit_repository.add(
            "review_approved" if approved else "review_rejected",
            actor=reviewer,
            target_type="document",
            target_id=document_id,
        )
        self.session.commit()
        return True

    def reviews(self, document_id: int):
        return self.session.scalars(select(Review).where(Review.document_id == document_id).order_by(Review.id)).all()
