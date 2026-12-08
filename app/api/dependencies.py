import logging

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.domain.models import User
from app.domain.schemas import UserRole
from app.repositories.audit_repository import AuditLogRepository
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.auth_repository import AuthRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.rag_repository import RagRepository
from app.repositories.multi_agent_repository import MultiAgentRunRepository
from app.services.analysis_service import AnalysisService
from app.services.auth_service import AuthService
from app.services.audit_service import AuditService
from app.services.document_service import DocumentService
from app.services.pdf_extractor import PdfTextExtractor
from app.services.rag_service import RagService
from app.services.multi_agent_service import MultiAgentWorkflowService
from app.services.tool_calling_service import ToolCallingService

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/login")
logger = logging.getLogger(__name__)


def get_session(request: Request):
    with request.app.state.session_factory() as session:
        yield session


def get_document_service(session: Session = Depends(get_session)):
    return DocumentService(DocumentRepository(session, AuditLogRepository(session)))


def get_analysis_service(request: Request, session: Session = Depends(get_session)):
    settings = request.app.state.settings
    audit_repository = AuditLogRepository(session)
    return AnalysisService(
        DocumentRepository(session, audit_repository),
        AnalysisRepository(session, audit_repository),
        settings.upload_dir,
        PdfTextExtractor(
            settings.max_analysis_pages,
            settings.max_analysis_text_chars,
            settings.ocr_languages,
            settings.ocr_page_timeout_seconds,
        ),
        request.app.state.llm_provider,
    )


def get_tool_calling_service(request: Request, session: Session = Depends(get_session)):
    audit_repository = AuditLogRepository(session)
    return ToolCallingService(
        DocumentRepository(session, audit_repository),
        audit_repository,
        request.app.state.llm_provider,
    )


def get_rag_service(request: Request, session: Session = Depends(get_session)):
    settings = request.app.state.settings
    return RagService(
        RagRepository(session),
        AuditLogRepository(session),
        settings.upload_dir,
        PdfTextExtractor(
            settings.max_analysis_pages,
            settings.max_analysis_text_chars,
            settings.ocr_languages,
            settings.ocr_page_timeout_seconds,
        ),
        request.app.state.rag_embedding_provider,
        request.app.state.rag_answer_provider,
        settings.rag_max_results,
        settings.rag_min_similarity,
    )


def get_multi_agent_workflow_service(
    request: Request,
    session: Session = Depends(get_session),
):
    settings = request.app.state.settings
    provider = request.app.state.llm_provider
    return _build_multi_agent_workflow_service(
        session,
        settings,
        request.app.state.multi_agent_graph,
        provider,
    )


def _build_multi_agent_workflow_service(session, settings, graph, provider):
    return MultiAgentWorkflowService(
        MultiAgentRunRepository(session, AuditLogRepository(session)),
        settings.upload_dir,
        PdfTextExtractor(
            settings.max_analysis_pages,
            settings.max_analysis_text_chars,
            settings.ocr_languages,
            settings.ocr_page_timeout_seconds,
        ),
        graph,
        provider.name if provider is not None else "disabled",
        provider.model if provider is not None else "",
        settings.multi_agent_run_stale_seconds,
    )


def run_multi_agent_workflow_background(
    session_factory,
    settings,
    graph,
    provider,
    document_id: int,
    run_id: str,
    actor_id: int,
) -> None:
    with session_factory() as session:
        actor = session.get(User, actor_id)
        if actor is None:
            logger.error("Multi-agent background run has no active user.")
            return
        service = _build_multi_agent_workflow_service(
            session,
            settings,
            graph,
            provider,
        )
        service.run_in_background(document_id, run_id, actor)


def get_auth_service(request: Request, session: Session = Depends(get_session)):
    settings = request.app.state.settings
    return AuthService(
        AuthRepository(session, AuditLogRepository(session)),
        settings.jwt_secret_key.get_secret_value() if settings.jwt_secret_key else None,
        settings.access_token_minutes,
        settings.refresh_token_days,
    )


def get_audit_service(session: Session = Depends(get_session)):
    return AuditService(AuditLogRepository(session))


def get_current_user(
    token: str = Depends(oauth2_scheme),
    service: AuthService = Depends(get_auth_service),
) -> User:
    user = service.authenticate_access_token(token)
    if user is None:
        raise HTTPException(status_code=401, detail="Credenciais inválidas.", headers={"WWW-Authenticate": "Bearer"})
    return user


def require_roles(*roles: UserRole):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if UserRole(user.role) not in roles:
            raise HTTPException(status_code=403, detail="Permissão insuficiente.")
        return user

    return dependency
