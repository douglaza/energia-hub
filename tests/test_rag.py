from types import SimpleNamespace

import fitz
import pytest
from pydantic import ValidationError

from agno.exceptions import EmbeddingError, ModelProviderError

from app.core.config import Settings
from app.services.rag_provider import AgnoEmbeddingProvider, AgnoRagAnswerProvider
from app.services.rag_service import _chunk_text

RAG_EVALUATION_CASES = [
    {
        "title": "Contrato de fornecimento",
        "page_text": "O prazo de vigência do contrato é de 24 meses, contado da assinatura.",
        "question": "Qual é o prazo de vigência do contrato?",
        "expected_excerpt": "24 meses",
    },
    {
        "title": "Relatório de tensão",
        "page_text": "A medição registrou tensão de 13,8 kV no ponto de conexão.",
        "question": "Qual foi a tensão medida no ponto de conexão?",
        "expected_excerpt": "13,8 kV",
    },
]


class FakeEmbeddingProvider:
    provider_name = "fake"
    model_id = "fixed-evaluation"

    def embed(self, texts):
        return [self.vector_for(text) for text in texts]

    @staticmethod
    def vector_for(text):
        normalized = text.casefold()
        if "tensão" in normalized:
            topic = 1
        elif "prazo" in normalized or "vigência" in normalized:
            topic = 0
        else:
            topic = 2
        vector = [0.0] * 384
        vector[topic] = 1.0
        return vector


class FakeAnswerProvider:
    def __init__(self):
        self.calls = []

    def answer(self, question, evidence):
        self.calls.append((question, evidence))
        return f"Resposta baseada na fonte {evidence[0][0]}."


def create_pdf(*texts):
    document = fitz.open()
    for text in texts:
        page = document.new_page()
        page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def upload_pdf(client, title, text):
    response = client.post(
        "/documents/upload",
        data={"title": title, "document_type": "contract"},
        files={"file": (f"{title}.pdf", create_pdf(text), "application/pdf")},
    )
    assert response.status_code == 201
    return response.json()["id"]


def upload_pdf_pages(client, title, pages):
    response = client.post(
        "/documents/upload",
        data={"title": title, "document_type": "contract"},
        files={"file": (f"{title}.pdf", create_pdf(*pages), "application/pdf")},
    )
    assert response.status_code == 201
    return response.json()["id"]


def test_fixed_rag_evaluation_returns_relevant_page_and_human_state_is_unchanged(client):
    client.app.state.rag_embedding_provider = FakeEmbeddingProvider()
    answer_provider = FakeAnswerProvider()
    client.app.state.rag_answer_provider = answer_provider

    for case in RAG_EVALUATION_CASES:
        document_id = upload_pdf(client, case["title"], case["page_text"])
        before = client.get(f"/documents/{document_id}").json()

        indexed = client.post(f"/documents/{document_id}/index")

        assert indexed.status_code == 200
        assert indexed.json()["document_id"] == document_id
        assert indexed.json()["chunks_indexed"] == 1
        assert client.post(f"/documents/{document_id}/index").json()["chunks_indexed"] == 1

        response = client.post(
            "/assistant/rag",
            json={"question": case["question"]},
        )

        assert response.status_code == 200
        result = response.json()
        assert result["answer"] == "Resposta baseada na fonte [S1]."
        assert result["sources"][0]["reference"] == "S1"
        assert result["sources"][0]["document_id"] == document_id
        assert result["sources"][0]["page_number"] == 1
        assert case["expected_excerpt"] in result["sources"][0]["excerpt"]
        assert answer_provider.calls[-1][1][0][0] == "[S1]"

        after = client.get(f"/documents/{document_id}").json()
        assert after["status"] == before["status"] == "pending_review"
        assert after["workflow_state"] == before["workflow_state"] == "NEW"

    assert client.get("/audit-logs?event_type=rag_indexed").json()
    assert client.get("/audit-logs?event_type=rag_query").json()


def test_rag_reports_insufficient_evidence_without_calling_llm(client):
    client.app.state.rag_embedding_provider = FakeEmbeddingProvider()
    answer_provider = FakeAnswerProvider()
    client.app.state.rag_answer_provider = answer_provider
    document_id = upload_pdf(
        client,
        "Contrato de fornecimento",
        RAG_EVALUATION_CASES[0]["page_text"],
    )
    assert client.post(f"/documents/{document_id}/index").status_code == 200

    response = client.post(
        "/assistant/rag",
        json={"question": "Qual foi a tensão medida na rede?"},
    )

    assert response.status_code == 200
    assert "evidências suficientes" in response.json()["answer"]
    assert response.json()["sources"] == []
    assert answer_provider.calls == []


def test_rag_requires_authentication_and_enabled_embeddings(client):
    auth_header = client.headers.pop("Authorization")
    try:
        unauthorized = client.post(
            "/assistant/rag",
            json={"question": "Quais evidências existem?"},
        )
        assert unauthorized.status_code == 401
    finally:
        client.headers["Authorization"] = auth_header

    client.app.state.rag_embedding_provider = None
    response = client.post(
        "/assistant/rag",
        json={"question": "Quais evidências existem?"},
    )
    assert response.status_code == 503


def test_index_requires_pdf_and_keeps_old_chunks_when_reindexing_fails(client):
    client.app.state.rag_embedding_provider = FakeEmbeddingProvider()
    response = client.post(
        "/documents",
        json={"title": "Cadastro sem arquivo", "document_type": "contract"},
    )
    document_id = response.json()["id"]
    assert client.post(f"/documents/{document_id}/index").status_code == 409

    class FailingEmbeddingProvider:
        def embed(self, texts):
            raise EmbeddingError("embedding unavailable")

    uploaded_id = upload_pdf(
        client,
        "PDF indexado",
        RAG_EVALUATION_CASES[0]["page_text"],
    )
    assert client.post(f"/documents/{uploaded_id}/index").status_code == 200

    client.app.state.rag_embedding_provider = FailingEmbeddingProvider()
    failed = client.post(f"/documents/{uploaded_id}/index")
    assert failed.status_code == 502
    assert client.get("/audit-logs?event_type=rag_index_failed").json()

    client.app.state.rag_embedding_provider = FakeEmbeddingProvider()
    client.app.state.rag_answer_provider = FakeAnswerProvider()
    response = client.post(
        "/assistant/rag",
        json={"question": RAG_EVALUATION_CASES[0]["question"]},
    )
    assert response.status_code == 200
    assert response.json()["sources"][0]["document_id"] == uploaded_id


def test_rag_does_not_mix_embeddings_from_different_models(client):
    embedding_provider = FakeEmbeddingProvider()
    client.app.state.rag_embedding_provider = embedding_provider
    answer_provider = FakeAnswerProvider()
    client.app.state.rag_answer_provider = answer_provider
    document_id = upload_pdf(
        client,
        RAG_EVALUATION_CASES[0]["title"],
        RAG_EVALUATION_CASES[0]["page_text"],
    )
    assert client.post(f"/documents/{document_id}/index").status_code == 200
    embedding_provider.model_id = "different-model"

    response = client.post(
        "/assistant/rag",
        json={"question": RAG_EVALUATION_CASES[0]["question"]},
    )

    assert response.status_code == 200
    assert response.json()["sources"] == []
    assert answer_provider.calls == []


def test_rag_source_reports_the_original_pdf_page(client):
    client.app.state.rag_embedding_provider = FakeEmbeddingProvider()
    client.app.state.rag_answer_provider = FakeAnswerProvider()
    client.app.state.settings.max_upload_bytes = 2048
    document_id = upload_pdf_pages(
        client,
        "Contrato com múltiplas páginas",
        [
            "Informações gerais sobre as partes e a finalidade do documento.",
            RAG_EVALUATION_CASES[1]["page_text"],
        ],
    )
    assert client.post(f"/documents/{document_id}/index").status_code == 200

    response = client.post(
        "/assistant/rag",
        json={"question": RAG_EVALUATION_CASES[1]["question"]},
    )

    assert response.status_code == 200
    assert response.json()["sources"][0]["page_number"] == 2
    assert "13,8 kV" in response.json()["sources"][0]["excerpt"]


def test_chunking_bounds_size_and_preserves_overlap():
    text = " ".join(f"termo{i:04}" for i in range(500))

    chunks = _chunk_text(text)

    assert len(chunks) > 1
    assert all(0 < len(chunk) <= 1200 for chunk in chunks)
    assert chunks[0][-40:] in chunks[1]


def test_openai_embeddings_require_a_configured_key_when_rag_is_enabled():
    with pytest.raises(ValidationError, match="RAG_EMBEDDING_API_KEY"):
        Settings(
            _env_file=None,
            rag_enabled=True,
            rag_embedding_provider="openai",
            rag_embedding_api_key=None,
            openai_api_key=None,
        )


def test_agno_embedding_provider_batches_and_orders_openai_vectors():
    vectors = [[float(index)] * 384 for index in range(2)]
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(data=[
            SimpleNamespace(index=1, embedding=vectors[1]),
            SimpleNamespace(index=0, embedding=vectors[0]),
        ])

    embedder = SimpleNamespace(
        id="text-embedding-3-small",
        openai_client=None,
        client=SimpleNamespace(
            embeddings=SimpleNamespace(create=create),
        ),
    )
    provider = AgnoEmbeddingProvider(embedder, "openai", "text-embedding-3-small")

    embeddings = provider.embed(["primeiro", "segundo"])

    assert embeddings == vectors
    assert calls == [{
        "input": ["primeiro", "segundo"],
        "model": "text-embedding-3-small",
        "dimensions": 384,
        "encoding_format": "float",
    }]


def test_agno_rag_answer_provider_includes_evidence_markers():
    class FakeAgent:
        def run(self, prompt):
            self.prompt = prompt
            return SimpleNamespace(content="A vigência é de 24 meses [S1].")

    agent = FakeAgent()
    provider = AgnoRagAnswerProvider(agent)

    answer = provider.answer(
        "Qual é a vigência?",
        [("[S1]", "A vigência é de 24 meses.")],
    )

    assert answer == "A vigência é de 24 meses [S1]."
    assert "Qual é a vigência?" in agent.prompt
    assert "[S1]\nA vigência é de 24 meses." in agent.prompt
    assert "não significam que eles estejam ausentes" in agent.prompt
    assert "mostre os valores e a operação" in agent.prompt
    assert "não se contradiga" in agent.prompt


def test_rag_converts_agno_model_errors_to_gateway_error(client):
    client.app.state.rag_embedding_provider = FakeEmbeddingProvider()
    document_id = upload_pdf(
        client,
        RAG_EVALUATION_CASES[0]["title"],
        RAG_EVALUATION_CASES[0]["page_text"],
    )
    assert client.post(f"/documents/{document_id}/index").status_code == 200

    class FailingAnswerProvider:
        def answer(self, question, evidence):
            raise ModelProviderError("provider unavailable")

    client.app.state.rag_answer_provider = FailingAnswerProvider()
    response = client.post(
        "/assistant/rag",
        json={"question": RAG_EVALUATION_CASES[0]["question"]},
    )

    assert response.status_code == 502
    assert client.get("/audit-logs?event_type=rag_query_failed").json()
