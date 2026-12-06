from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_user, get_rag_service, get_tool_calling_service
from app.domain.models import User
from app.domain.schemas import (
    AssistantQueryRequest,
    AssistantQueryResponse,
    RagQueryRequest,
    RagQueryResponse,
)
from app.services.rag_service import RagService
from app.services.tool_calling_service import ToolCallingService

router = APIRouter(prefix="/assistant", tags=["Assistente"])


@router.post("/query", response_model=AssistantQueryResponse)
def query_assistant(
    payload: AssistantQueryRequest,
    user: User = Depends(get_current_user),
    service: ToolCallingService = Depends(get_tool_calling_service),
):
    return service.ask(payload.question, user)


@router.post("/rag", response_model=RagQueryResponse)
def query_rag(
    payload: RagQueryRequest,
    user: User = Depends(get_current_user),
    service: RagService = Depends(get_rag_service),
):
    return service.query(payload.question, user)
