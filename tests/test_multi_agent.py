import json
from uuid import uuid4

import fitz
import httpx
from langgraph.checkpoint.postgres import PostgresSaver
from openai import OpenAI
from psycopg_pool import ConnectionPool
from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.domain.models import Document, User
from app.repositories.audit_repository import AuditLogRepository
from app.repositories.multi_agent_repository import MultiAgentRunRepository
from app.services.llm_provider import OpenAICompatibleProvider
from app.services.multi_agent_graph import build_multi_agent_graph

_OUTPUTS = {
    "classifier": {
        "document_type": "technical_report",
        "confidence": 0.96,
        "rationale": "O documento apresenta medições e análise técnica.",
    },
    "extractor": {
        "supplier": None,
        "contract_value": None,
        "dates_or_periods": ["02/12/2026"],
        "key_facts": ["Relatório de demonstração."],
    },
    "compliance": {
        "findings": [],
        "limitations": ["A revisão é preliminar e exige conferência humana."],
    },
    "reviewer": {
        "items": [
            {
                "check": "Conferir os dados e documentos de origem.",
                "reason": "A extração automatizada precisa de validação humana.",
            }
        ],
    },
}


def create_document_pdf():
    pdf = fitz.open()
    page = pdf.new_page()
    page.insert_text(
        (72, 72),
        "Relatório técnico fictício. Medição de teste registrada em 02/12/2026.",
    )
    content = pdf.tobytes()
    pdf.close()
    return content


def configure_multi_agent_graph(client, *, fail_compliance_once=False):
    calls = {step: 0 for step in _OUTPUTS}

    def handle_request(request):
        body = json.loads(request.content)
        system_prompt = body["messages"][0]["content"].lower()
        step = next(
            name for name in calls
            if f"você é o {name}" in system_prompt
        )
        calls[step] += 1
        output = _OUTPUTS[step]
        if step == "compliance" and fail_compliance_once and calls[step] == 1:
            output = {"findings": "invalid", "limitations": []}
        response_body = {
            "id": f"chatcmpl-{uuid4()}",
            "object": "chat.completion",
            "created": 1,
            "model": "fake-model",
            "choices": [{
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": json.dumps(output),
                },
                "finish_reason": "stop",
            }],
        }
        return httpx.Response(200, json=response_body)

    http_client = httpx.Client(transport=httpx.MockTransport(handle_request))
    llm_client = OpenAI(
        api_key="unit-test-key",
        base_url="http://test/v1",
        http_client=http_client,
    )
    provider = OpenAICompatibleProvider(llm_client, "test", "fake-model")
    connection_url = make_url(client.app.state.settings.database_url).set(
        drivername="postgresql"
    )
    pool = ConnectionPool(
        conninfo=connection_url.render_as_string(hide_password=False),
        min_size=1,
        max_size=2,
        kwargs={"autocommit": True, "prepare_threshold": 0},
        open=False,
    )
    pool.open(wait=True)
    checkpointer = PostgresSaver(pool)
    checkpointer.setup()
    client.app.state.llm_provider = provider
    client.app.state.multi_agent_graph = build_multi_agent_graph(
        provider,
        checkpointer,
        max_output_tokens=1200,
    )
    return pool, provider, http_client, calls


def upload_document(client):
    client.app.state.settings.max_upload_bytes = 4096
    response = client.post(
        "/documents/upload",
        data={"title": "Relatório técnico de teste", "document_type": "technical_report"},
        files={
            "file": (
                "relatorio.pdf",
                create_document_pdf(),
                "application/pdf",
            )
        },
    )
    assert response.status_code == 201
    document_id = response.json()["id"]
    transition = client.post(
        f"/documents/{document_id}/workflow/transitions",
        json={"target_state": "PROCESSING"},
    )
    assert transition.status_code == 200
    return document_id


def test_multi_agent_run_is_structured_idempotent_and_preserves_human_workflow(client):
    pool, provider, http_client, calls = configure_multi_agent_graph(client)
    try:
        document_id = upload_document(client)
        response = client.post(
            f"/documents/{document_id}/multi-agent-analysis",
        )

        assert response.status_code == 202
        assert response.headers["location"] == (
            f"/documents/{document_id}/multi-agent-analysis"
        )
        assert response.headers["retry-after"] == "2"
        result = response.json()
        assert result["status"] == "queued"
        assert calls == {step: 1 for step in _OUTPUTS}
        fetched = client.get(
            f"/documents/{document_id}/multi-agent-analysis",
        )
        assert fetched.status_code == 200
        completed = fetched.json()
        assert completed["status"] == "succeeded"
        assert completed["completed_steps"] == [
            "classifier",
            "extractor",
            "compliance",
            "reviewer",
        ]
        assert completed["outputs"]["classification"]["document_type"] == "technical_report"
        assert completed["outputs"]["reviewer_checklist"]["items"]
        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert "multi_agent_runs_total" in metrics.text
        assert "llm_requests_total" in metrics.text

        repeated = client.post(
            f"/documents/{document_id}/multi-agent-analysis",
        )
        assert repeated.status_code == 200
        assert repeated.json()["run_id"] == completed["run_id"]
        assert calls == {step: 1 for step in _OUTPUTS}

        fetched_again = client.get(
            f"/documents/{document_id}/multi-agent-analysis",
        )
        assert fetched_again.status_code == 200
        assert fetched_again.json()["run_id"] == completed["run_id"]

        document = client.get(f"/documents/{document_id}").json()
        assert document["status"] == "pending_review"
        assert document["workflow_state"] == "PROCESSING"
        assert client.get(f"/documents/{document_id}/reviews").json() == []
        assert client.get(
            "/audit-logs?event_type=multi_agent_step_completed"
        ).json()
    finally:
        provider.close()
        http_client.close()
        pool.close()


def test_multi_agent_retry_resumes_from_last_persisted_stage_without_repeating_calls(client):
    pool, provider, http_client, calls = configure_multi_agent_graph(
        client,
        fail_compliance_once=True,
    )
    document_id = upload_document(client)
    try:
        accepted = client.post(
            f"/documents/{document_id}/multi-agent-analysis",
        )
        assert accepted.status_code == 202

        partial = client.get(
            f"/documents/{document_id}/multi-agent-analysis",
        ).json()
        assert partial["status"] == "failed"
        assert partial["current_step"] == "compliance"
        assert partial["completed_steps"] == ["classifier", "extractor"]
        assert partial["error_code"] == "invalid_structured_output"
        assert calls == {
            "classifier": 1,
            "extractor": 1,
            "compliance": 1,
            "reviewer": 0,
        }

        provider.close()
        http_client.close()
        pool.close()
        pool, provider, http_client, calls = configure_multi_agent_graph(client)
        resumed = client.post(
            f"/documents/{document_id}/multi-agent-analysis",
        )

        assert resumed.status_code == 202
        completed = client.get(
            f"/documents/{document_id}/multi-agent-analysis",
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "succeeded"
        assert completed.json()["completed_steps"] == [
            "classifier",
            "extractor",
            "compliance",
            "reviewer",
        ]
        assert calls == {
            "classifier": 0,
            "extractor": 0,
            "compliance": 1,
            "reviewer": 1,
        }
    finally:
        provider.close()
        http_client.close()
        pool.close()


def test_multi_agent_endpoint_requires_enabled_graph(client):
    document_id = upload_document(client)

    response = client.post(
        f"/documents/{document_id}/multi-agent-analysis",
    )

    assert response.status_code == 503


def test_multi_agent_get_can_report_a_queued_run(client):
    document_id = upload_document(client)
    with client.app.state.session_factory() as session:
        document = session.get(Document, document_id)
        actor = session.scalar(select(User).where(User.username == "test-admin"))
        assert document is not None
        assert actor is not None
        repository = MultiAgentRunRepository(
            session,
            AuditLogRepository(session),
        )
        repository.get_or_create(
            document,
            "a" * 64,
            "ollama",
            "llama3.2",
            actor,
        )

    response = client.get(
        f"/documents/{document_id}/multi-agent-analysis",
    )

    assert response.status_code == 200
    assert response.json()["status"] == "queued"
    assert response.json()["completed_steps"] == []


def test_multi_agent_configuration_requires_an_llm_provider():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="LLM_PROVIDER"):
        Settings(
            _env_file=None,
            multi_agent_enabled=True,
            llm_provider="disabled",
        )
