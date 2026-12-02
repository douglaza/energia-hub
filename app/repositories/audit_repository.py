from sqlalchemy import select
from sqlalchemy.orm import Session
from app.domain.models import AuditLog, User


class AuditLogRepository:
    def __init__(self, session: Session):
        self.session = session

    def add(
        self,
        event_type: str,
        actor: User | None = None,
        target_type: str | None = None,
        target_id: str | int | None = None,
        details: dict | None = None,
        actor_username: str | None = None,
    ) -> None:
        self.session.add(AuditLog(
            event_type=event_type,
            actor_user_id=actor.id if actor is not None else None,
            actor_username=actor.username if actor is not None else actor_username,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details=details,
        ))

    def list(self, event_type: str | None, offset: int, limit: int) -> list[AuditLog]:
        statement = select(AuditLog).order_by(AuditLog.id.desc()).offset(offset).limit(limit)
        if event_type is not None:
            statement = statement.where(AuditLog.event_type == event_type)
        return list(self.session.scalars(statement).all())
