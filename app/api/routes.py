from pathlib import Path
from uuid import uuid4
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from app.api.dependencies import (
    get_analysis_service,
    get_current_user,
    get_document_service,
    require_roles,
    get_rag_service,
    get_multi_agent_workflow_service,
    run_multi_agent_workflow_background,
)
from app.domain.models import User
from app.domain.schemas import (
    AnalysisResponse,
    DocumentCreate,
    DocumentResponse,
    DocumentStatus,
    DocumentType,
    HumanReview,
    RagIndexResponse,
    MultiAgentWorkflowResponse,
    ReviewResponse,
    UserRole,
    WorkflowState,
    WorkflowTransitionRequest,
)
from app.services.analysis_service import AnalysisService
from app.services.document_service import DocumentService
from app.services.rag_service import RagService
from app.services.multi_agent_service import MultiAgentWorkflowService

router = APIRouter(prefix="/documents", tags=["Documentos"])
ALL_ROLES = (UserRole.admin, UserRole.supervisor, UserRole.analyst)
REVIEW_ROLES = (UserRole.admin, UserRole.supervisor)


@router.post("", response_model=DocumentResponse, status_code=201)
def create_document(
    payload: DocumentCreate,
    user: User = Depends(require_roles(*ALL_ROLES)),
    service: DocumentService = Depends(get_document_service),
):
    return service.create(payload, user)


@router.post("/upload", response_model=DocumentResponse, status_code=201)
async def upload_document(
    request: Request,
    title: str = Form(min_length=1, max_length=200),
    document_type: DocumentType = Form(),
    file: UploadFile = File(),
    user: User = Depends(require_roles(*ALL_ROLES)),
    service: DocumentService = Depends(get_document_service),
):
    title = title.strip()
    if not title:
        raise HTTPException(status_code=422, detail="O título é obrigatório.")
    filename = Path((file.filename or "").replace("\\", "/")).name
    if not filename.lower().endswith(".pdf") or len(filename) > 255:
        raise HTTPException(status_code=415, detail="Envie um arquivo PDF com nome de até 255 caracteres.")
    storage_name = f"{uuid4().hex}.pdf"
    destination = request.app.state.settings.upload_dir / storage_name
    total = 0
    try:
        with destination.open("xb") as output:
            first_chunk = True
            while chunk := await file.read(64 * 1024):
                if first_chunk and not chunk.startswith(b"%PDF-"):
                    raise HTTPException(status_code=415, detail="O conteúdo não possui assinatura PDF.")
                first_chunk = False
                total += len(chunk)
                if total > request.app.state.settings.max_upload_bytes:
                    raise HTTPException(status_code=413, detail="Arquivo excede o limite configurado.")
                output.write(chunk)
            if total == 0:
                raise HTTPException(status_code=422, detail="Arquivo vazio.")
        return service.create(
            DocumentCreate(title=title, document_type=document_type),
            user,
            filename,
            storage_name,
        )
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    status: DocumentStatus | None = None,
    workflow_state: WorkflowState | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    _: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    return service.list(
        status.value if status is not None else None,
        workflow_state.value if workflow_state is not None else None,
        offset,
        limit,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: int,
    _: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    return service.get(document_id)


@router.get("/{document_id}/file", response_class=FileResponse)
def download_document(
    document_id: int,
    request: Request,
    _: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    document = service.get(document_id)
    if document.storage_name is None:
        raise HTTPException(status_code=404, detail="Documento cadastrado sem arquivo.")
    path = request.app.state.settings.upload_dir / document.storage_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado no armazenamento.")
    return FileResponse(path, media_type="application/pdf", filename=document.original_filename)


@router.post("/{document_id}/analysis", response_model=AnalysisResponse, status_code=201)
def analyze_document(
    document_id: int,
    user: User = Depends(get_current_user),
    service: AnalysisService = Depends(get_analysis_service),
):
    return service.analyze(document_id, user)


@router.get("/{document_id}/analyses", response_model=list[AnalysisResponse])
def list_document_analyses(
    document_id: int,
    _: User = Depends(get_current_user),
    service: AnalysisService = Depends(get_analysis_service),
):
    return service.list_analyses(document_id)


@router.post("/{document_id}/index", response_model=RagIndexResponse)
def index_document(
    document_id: int,
    user: User = Depends(get_current_user),
    service: RagService = Depends(get_rag_service),
):
    return service.index_document(document_id, user)


@router.post(
    "/{document_id}/multi-agent-analysis",
    response_model=MultiAgentWorkflowResponse,
    status_code=202,
)
def run_multi_agent_analysis(
    document_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    response: Response,
    user: User = Depends(get_current_user),
    service: MultiAgentWorkflowService = Depends(get_multi_agent_workflow_service),
):
    run = service.enqueue(document_id, user)
    if run.status.value == "succeeded":
        response.status_code = 200
        return run

    response.headers["Location"] = f"/documents/{document_id}/multi-agent-analysis"
    response.headers["Retry-After"] = "2"
    background_tasks.add_task(
        run_multi_agent_workflow_background,
        request.app.state.session_factory,
        request.app.state.settings,
        request.app.state.multi_agent_graph,
        request.app.state.llm_provider,
        document_id,
        run.run_id,
        user.id,
    )
    return run


@router.get(
    "/{document_id}/multi-agent-analysis",
    response_model=MultiAgentWorkflowResponse,
)
def get_multi_agent_analysis(
    document_id: int,
    _: User = Depends(get_current_user),
    service: MultiAgentWorkflowService = Depends(get_multi_agent_workflow_service),
):
    return service.get_latest(document_id)


@router.post("/{document_id}/workflow/transitions", response_model=DocumentResponse)
def transition_document_workflow(
    document_id: int,
    payload: WorkflowTransitionRequest,
    user: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    return service.transition_workflow(document_id, payload.target_state, user)


@router.post("/{document_id}/review", response_model=DocumentResponse)
def review_document(
    document_id: int,
    payload: HumanReview,
    user: User = Depends(require_roles(*REVIEW_ROLES)),
    service: DocumentService = Depends(get_document_service),
):
    return service.review(document_id, payload, user)


@router.get("/{document_id}/reviews", response_model=list[ReviewResponse])
def review_history(
    document_id: int,
    _: User = Depends(get_current_user),
    service: DocumentService = Depends(get_document_service),
):
    service.get(document_id)
    return service.repository.reviews(document_id)
