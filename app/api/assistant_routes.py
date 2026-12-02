from fastapi import APIRouter, Depends

from app.api.dependencies import get_current_user, get_tool_calling_service
from app.domain.models import User
from app.domain.schemas import AssistantQueryRequest, AssistantQueryResponse
from app.services.tool_calling_service import ToolCallingService

router = APIRouter(prefix="/assistant", tags=["Assistente"])


@router.post("/query", response_model=AssistantQueryResponse)
def query_assistant(
    payload: AssistantQueryRequest,
    user: User = Depends(get_current_user),
    service: ToolCallingService = Depends(get_tool_calling_service),
):
    return service.ask(payload.question, user)
