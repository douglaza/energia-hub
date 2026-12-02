from datetime import datetime
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from app.domain.models import RefreshToken, User
from app.repositories.audit_repository import AuditLogRepository


class AuthRepository:
    def __init__(self, session: Session, audit_repository: AuditLogRepository):
        self.session = session
        self.audit_repository = audit_repository

    def get_user_by_username(self, username: str) -> User | None:
        return self.session.scalar(select(User).where(User.username == username))

    def get_user_by_id(self, user_id: int) -> User | None:
        return self.session.get(User, user_id)

    def create_user(self, user: User) -> User:
        self.session.add(user)
        self.session.flush()
        self.audit_repository.add(
            "user_created",
            actor_username="cli",
            target_type="user",
            target_id=user.id,
            details={"username": user.username, "role": user.role},
        )
        self.session.commit()
        self.session.refresh(user)
        return user

    def record_login_failure(self, username: str) -> None:
        self.audit_repository.add(
            "login_failed",
            target_type="user",
            details={"username": username},
        )
        self.session.commit()

    def create_refresh_token(
        self, user: User, jti: str, expires_at: datetime, event_type: str
    ) -> None:
        self.session.add(RefreshToken(jti=jti, user_id=user.id, expires_at=expires_at))
        self.audit_repository.add(event_type, actor=user, target_type="user", target_id=user.id)
        self.session.commit()

    def rotate_refresh_token(
        self,
        old_jti: str,
        user: User,
        new_jti: str,
        expires_at: datetime,
        now: datetime,
    ) -> bool:
        result = self.session.execute(
            update(RefreshToken)
            .where(
                RefreshToken.jti == old_jti,
                RefreshToken.user_id == user.id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .values(revoked_at=now)
            .returning(RefreshToken.jti)
        )
        if result.scalar_one_or_none() is None:
            self.session.rollback()
            return False
        self.session.add(RefreshToken(jti=new_jti, user_id=user.id, expires_at=expires_at))
        self.audit_repository.add(
            "refresh_token_rotated", actor=user, target_type="user", target_id=user.id
        )
        self.session.commit()
        return True
