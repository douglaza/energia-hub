from app.domain.models import AuditLog
from app.repositories.audit_repository import AuditLogRepository


class AuditService:
    def __init__(self, repository: AuditLogRepository):
        self.repository = repository

    def list(self, event_type: str | None, offset: int, limit: int) -> list[AuditLog]:
        return self.repository.list(event_type, offset, limit)
