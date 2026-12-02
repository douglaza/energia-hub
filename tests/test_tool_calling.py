import json
from types import SimpleNamespace

from app.services.llm_provider import (
    FunctionToolCall,
    OpenAICompatibleProvider,
    ToolCallingTurn,
)
from app.services.tool_calling_service import TOOL_DEFINITIONS


class FakeToolProvider:
    name = "test-provider"
    model = "test-model"

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []

    def generate_with_tools(self, messages, tools):
        self.calls.append({"messages": messages, "tools": tools})
        return self.turns.pop(0)


def test_search_contracts_calls_tool_then_returns_answer_and_audit(client):
    client.post(
        "/documents",
        json={"title": "Contrato Alfa de Teste", "document_type": "contract"},
    )
    client.post(
        "/documents",
        json={"title": "Ordem Alfa de Teste", "document_type": "service_order"},
    )
    provider = FakeToolProvider([
        ToolCallingTurn(
            content=None,
            tool_calls=[
                FunctionToolCall(
                    "call-1",
                    "search_contracts",
                    json.dumps({"query": "Alfa", "limit": 5}),
                )
            ],
        ),
        ToolCallingTurn(content="Encontrei um contrato Alfa.", tool_calls=[]),
    ])
    client.app.state.llm_provider = provider

    response = client.post(
        "/assistant/query",
        json={"question": "Encontre os contratos com Alfa."},
    )

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Encontrei um contrato Alfa.",
        "tools_used": ["search_contracts"],
    }
    tool_message = provider.calls[1]["messages"][-1]
    tool_result = json.loads(tool_message["content"])
    assert [document["title"] for document in tool_result["documents"]] == [
        "Contrato Alfa de Teste"
    ]
    assert provider.calls[0]["tools"] == TOOL_DEFINITIONS

    audit = client.get("/audit-logs?event_type=tool_invoked").json()
    assert audit[0]["target_id"] == "search_contracts"
    assert audit[0]["details"] == {"outcome": "succeeded", "result_count": 1}


def test_search_documents_applies_title_and_type_filters(client):
    client.post(
        "/documents",
        json={"title": "Inspeção Alfa", "document_type": "service_order"},
    )
    client.post(
        "/documents",
        json={"title": "Inspeção Alfa", "document_type": "technical_report"},
    )
    client.app.state.llm_provider = FakeToolProvider([
        ToolCallingTurn(
            content=None,
            tool_calls=[
                FunctionToolCall(
                    "call-1",
                    "search_documents",
                    '{"query":"Alfa","document_type":"service_order"}',
                )
            ],
        ),
        ToolCallingTurn(content="Encontrei uma ordem de serviço.", tool_calls=[]),
    ])

    response = client.post(
        "/assistant/query",
        json={"question": "Pesquise ordens de serviço com Alfa."},
    )

    assert response.status_code == 200
    result = json.loads(client.app.state.llm_provider.calls[1]["messages"][-1]["content"])
    assert len(result["documents"]) == 1
    assert result["documents"][0]["title"] == "Inspeção Alfa"
    assert result["documents"][0]["document_type"] == "service_order"


def test_analyst_can_query_pending_review_metadata(client, user_token_factory):
    document = client.post(
        "/documents",
        json={"title": "Documento pendente", "document_type": "contract"},
    ).json()
    for state in ("PROCESSING", "ANALYZED", "PENDING_REVIEW"):
        response = client.post(
            f"/documents/{document['id']}/workflow/transitions",
            json={"target_state": state},
        )
        assert response.status_code == 200
    analyst_token = user_token_factory("analyst-tools", "analyst")["access_token"]
    client.headers.update({"Authorization": f"Bearer {analyst_token}"})
    client.app.state.llm_provider = FakeToolProvider([
        ToolCallingTurn(
            content=None,
            tool_calls=[
                FunctionToolCall("call-1", "get_pending_reviews", '{"limit": 10}')
            ],
        ),
        ToolCallingTurn(content="Há um documento pendente.", tool_calls=[]),
    ])

    response = client.post(
        "/assistant/query",
        json={"question": "Liste as revisões pendentes."},
    )

    assert response.status_code == 200
    assert response.json()["tools_used"] == ["get_pending_reviews"]
    tool_result = json.loads(client.app.state.llm_provider.calls[1]["messages"][-1]["content"])
    assert [item["id"] for item in tool_result["documents"]] == [document["id"]]
    audit = client.app.state.session_factory()
    try:
        from sqlalchemy import select

        from app.domain.models import AuditLog

        event = audit.scalar(
            select(AuditLog)
            .where(AuditLog.event_type == "tool_invoked")
            .order_by(AuditLog.id.desc())
        )
        assert event.actor_username == "analyst-tools"
        assert event.details["result_count"] == 1
    finally:
        audit.close()


def test_assistant_query_requires_authentication(client):
    client.headers.pop("Authorization")
    client.app.state.llm_provider = FakeToolProvider([])

    response = client.post(
        "/assistant/query",
        json={"question": "Pesquise documentos."},
    )

    assert response.status_code == 401
    assert client.app.state.llm_provider.calls == []


def test_assistant_query_requires_configured_provider(client):
    client.app.state.llm_provider = None

    response = client.post(
        "/assistant/query",
        json={"question": "Pesquise documentos."},
    )

    assert response.status_code == 503


def test_invalid_tool_arguments_are_rejected_and_audited(client):
    client.app.state.llm_provider = FakeToolProvider([
        ToolCallingTurn(
            content=None,
            tool_calls=[
                FunctionToolCall(
                    "call-1",
                    "search_documents",
                    '{"sql":"DROP TABLE documents"}',
                )
            ],
        )
    ])

    response = client.post(
        "/assistant/query",
        json={"question": "Pesquise documentos."},
    )

    assert response.status_code == 502
    assert client.get("/documents").status_code == 200
    audit = client.get("/audit-logs?event_type=tool_invocation_denied").json()
    assert audit[0]["target_id"] == "search_documents"
    assert audit[0]["details"]["reason_code"] == "invalid_arguments"


def test_tool_invocation_budget_is_enforced_and_audited(client):
    client.app.state.llm_provider = FakeToolProvider([
        ToolCallingTurn(
            content=None,
            tool_calls=[
                FunctionToolCall(
                    f"call-{index}",
                    "search_documents",
                    "{}",
                )
                for index in range(6)
            ],
        )
    ])

    response = client.post(
        "/assistant/query",
        json={"question": "Pesquise documentos."},
    )

    assert response.status_code == 502
    audit = client.get("/audit-logs?event_type=tool_invocation_denied").json()
    assert len(audit) == 1
    assert all(
        event["details"]["reason_code"] == "tool_call_limit_exceeded"
        for event in audit
    )


def test_openai_compatible_provider_requests_tool_choice_and_parses_call():
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content=None,
                        tool_calls=[
                            SimpleNamespace(
                                type="function",
                                id="call-1",
                                function=SimpleNamespace(
                                    name="search_documents",
                                    arguments='{"limit": 3}',
                                ),
                            )
                        ],
                    )
                )
            ]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    provider = OpenAICompatibleProvider(client, "test", "test-model")

    turn = provider.generate_with_tools(
        [{"role": "user", "content": "Pesquise"}],
        TOOL_DEFINITIONS,
    )

    assert turn.tool_calls == [
        FunctionToolCall("call-1", "search_documents", '{"limit": 3}')
    ]
    assert calls[0]["tool_choice"] == "auto"
    assert "response_format" not in calls[0]


def test_unsupported_mutating_tool_is_never_executed(client):
    client.app.state.llm_provider = FakeToolProvider([
        ToolCallingTurn(
            content=None,
            tool_calls=[
                FunctionToolCall(
                    "call-1",
                    "approve_document",
                    '{"document_id":1}',
                )
            ],
        )
    ])

    response = client.post(
        "/assistant/query",
        json={"question": "Aprove o documento 1."},
    )

    assert response.status_code == 502
    audit = client.get("/audit-logs?event_type=tool_invocation_denied").json()
    assert audit[0]["target_id"] == "approve_document"
    assert audit[0]["details"]["reason_code"] == "tool_not_allowed"
