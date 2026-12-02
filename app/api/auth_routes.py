from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import OAuth2PasswordRequestForm
from app.api.dependencies import get_audit_service, get_auth_service, require_roles
from app.domain.models import User
from app.domain.schemas import AuditLogResponse, RefreshRequest, TokenResponse, UserRole
from app.services.audit_service import AuditService
from app.services.auth_service import AuthService


router = APIRouter(tags=["Segurança e auditoria"])


@router.post("/login", response_model=TokenResponse)
def login(
    credentials: OAuth2PasswordRequestForm = Depends(),
    service: AuthService = Depends(get_auth_service),
):
    tokens = service.login(credentials.username, credentials.password)
    if tokens is None:
        raise HTTPException(
            status_code=401,
            detail="Usuário ou senha inválidos.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return tokens


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    payload: RefreshRequest,
    service: AuthService = Depends(get_auth_service),
):
    tokens = service.refresh(payload.refresh_token)
    if tokens is None:
        raise HTTPException(
            status_code=401,
            detail="Refresh token inválido, expirado ou já utilizado.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return tokens


@router.get("/audit-logs", response_model=list[AuditLogResponse])
def audit_logs(
    event_type: str | None = Query(default=None, min_length=1, max_length=80),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _: User = Depends(require_roles(UserRole.admin, UserRole.supervisor)),
    service: AuditService = Depends(get_audit_service),
):
    return service.list(event_type, offset, limit)
