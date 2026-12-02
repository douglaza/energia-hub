from typing import Literal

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

    def record_tool_invocation(
        self,
        tool_name: str,
        actor: User,
        outcome: Literal["succeeded", "denied", "failed"],
        result_count: int | None = None,
        reason_code: str | None = None,
    ) -> None:
        event_type = {
            "succeeded": "tool_invoked",
            "denied": "tool_invocation_denied",
            "failed": "tool_invocation_failed",
        }[outcome]
        details = {"outcome": outcome}
        if result_count is not None:
            details["result_count"] = result_count
        if reason_code is not None:
            details["reason_code"] = reason_code
        self.add(
            event_type,
            actor=actor,
            target_type="tool",
            target_id=tool_name,
            details=details,
        )
        self.session.commit()

    def list(self, event_type: str | None, offset: int, limit: int) -> list[AuditLog]:
        statement = select(AuditLog).order_by(AuditLog.id.desc()).offset(offset).limit(limit)
        if event_type is not None:
            statement = statement.where(AuditLog.event_type == event_type)
        return list(self.session.scalars(statement).all())
