import hashlib
import json
from types import SimpleNamespace

import fitz
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings
from app.services.pdf_extractor import PdfTextExtractor
from app.services.llm_provider import (
    OpenAICompatibleProvider,
    ProviderRequestError,
    build_llm_provider,
)


class FakeProvider:
    name = "test-provider"
    model = "test-model"

    def __init__(self, response: str, expected_document_type: str = "contract"):
        self.response = response
        self.expected_document_type = expected_document_type
        self.document_text = None

    def generate(self, document_type: str, document_text: str) -> str:
        assert document_type == self.expected_document_type
        self.document_text = document_text
        return self.response


class FailingProvider(FakeProvider):
    def generate(self, document_type: str, document_text: str) -> str:
        raise ProviderRequestError


def create_text_pdf(
    text: str = "Fornecedor Alfa Ltda. Valor total R$ 1250,00. Prazo de entrega de 30 dias.",
) -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text)
    content = document.tobytes()
    document.close()
    return content


def upload_for_analysis(client, content: bytes, document_type: str = "contract") -> int:
    response = client.post(
        "/documents/upload",
        data={"title": "Documento de teste", "document_type": document_type},
        files={"file": ("contrato.pdf", content, "application/pdf")},
    )
    assert response.status_code == 201
    document_id = response.json()["id"]
    transition = client.post(
        f"/documents/{document_id}/workflow/transitions",
        json={"target_state": "PROCESSING"},
    )
    assert transition.status_code == 200
    return document_id


def test_analysis_is_structured_versioned_and_keeps_review_human(client):
    content = create_text_pdf()
    provider = FakeProvider(json.dumps({
        "document_type": "contract",
        "supplier": "Fornecedor Alfa Ltda.",
        "value": 1250.0,
        "risks": ["Prazo de entrega precisa ser confirmado."],
    }))
    client.app.state.llm_provider = provider
    document_id = upload_for_analysis(client, content)

    response = client.post(f"/documents/{document_id}/analysis")
    assert response.status_code == 201
    analysis = response.json()
    assert analysis["version"] == 1
    assert analysis["status"] == "succeeded"
    assert analysis["source_sha256"] == hashlib.sha256(content).hexdigest()
    assert analysis["provider"] == "test-provider"
    assert analysis["extraction_method"] == "pymupdf"
    assert analysis["result"]["supplier"] == "Fornecedor Alfa Ltda."
    assert "Valor total" in provider.document_text
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "documents_processed_total" in metrics.text
    assert 'workflow="analysis"' in metrics.text
    assert "analysis_duration_seconds_count" in metrics.text

    document = client.get(f"/documents/{document_id}").json()
    assert document["status"] == "pending_review"
    assert document["workflow_state"] == "ANALYZED"
    assert client.get(f"/documents/{document_id}/reviews").json() == []
    transitions = client.get("/audit-logs?event_type=workflow_transitioned").json()
    assert transitions[0]["details"]["to_state"] == "ANALYZED"

    second = client.post(f"/documents/{document_id}/analysis")
    assert second.status_code == 201
    assert second.json()["version"] == 2
    assert len(client.get(f"/documents/{document_id}/analyses").json()) == 2
    assert client.get("/audit-logs?event_type=analysis_succeeded").status_code == 200


@pytest.mark.parametrize(
    ("document_text", "expected_value"),
    [
        ("Ordem de serviço. Valor estimado R$ 850,00.", 850.0),
        (
            "Valor estimado R$ 850,00. Multa contratual R$ 100,00.",
            None,
        ),
    ],
)
def test_missing_model_value_uses_only_unambiguous_brl_amount(
    client,
    document_text,
    expected_value,
):
    client.app.state.llm_provider = FakeProvider(
        json.dumps({
            "document_type": "service_order",
            "supplier": "Aurora Energia de Demonstração S.A.",
            "value": None,
            "risks": [],
        }),
        expected_document_type="service_order",
    )
    document_id = upload_for_analysis(
        client,
        create_text_pdf(document_text),
        document_type="service_order",
    )

    response = client.post(f"/documents/{document_id}/analysis")

    assert response.status_code == 201
    assert response.json()["result"]["value"] == expected_value


def test_invalid_structured_output_is_persisted_as_failure(client):
    client.app.state.llm_provider = FakeProvider('{"document_type": "", "unknown": true}')
    document_id = upload_for_analysis(client, create_text_pdf())

    response = client.post(f"/documents/{document_id}/analysis")
    assert response.status_code == 502

    analyses = client.get(f"/documents/{document_id}/analyses").json()
    assert len(analyses) == 1
    assert analyses[0]["status"] == "failed"
    assert analyses[0]["error_code"] == "invalid_structured_output"
    assert analyses[0]["result"] is None
    assert client.get(f"/documents/{document_id}").json()["status"] == "pending_review"


def test_unconfigured_provider_is_reported_and_failure_is_persisted(client):
    client.app.state.llm_provider = None
    document_id = upload_for_analysis(client, create_text_pdf())

    response = client.post(f"/documents/{document_id}/analysis")
    assert response.status_code == 503

    analysis = client.get(f"/documents/{document_id}/analyses").json()[0]
    assert analysis["status"] == "failed"
    assert analysis["error_code"] == "provider_not_configured"
    assert analysis["extraction_method"] == "not_started"


def test_provider_failure_is_persisted_without_advancing_workflow(client):
    client.app.state.llm_provider = FailingProvider("")
    document_id = upload_for_analysis(client, create_text_pdf())

    response = client.post(f"/documents/{document_id}/analysis")
    assert response.status_code == 502

    analysis = client.get(f"/documents/{document_id}/analyses").json()[0]
    assert analysis["status"] == "failed"
    assert analysis["error_code"] == "provider_request_failed"
    document = client.get(f"/documents/{document_id}").json()
    assert document["workflow_state"] == "PROCESSING"
    assert document["status"] == "pending_review"


def test_invalid_pdf_analysis_failure_is_persisted(client):
    client.app.state.llm_provider = FakeProvider("")
    document_id = upload_for_analysis(client, b"%PDF-not-a-valid-document")

    response = client.post(f"/documents/{document_id}/analysis")
    assert response.status_code == 422

    analysis = client.get(f"/documents/{document_id}/analyses").json()[0]
    assert analysis["status"] == "failed"
    assert analysis["error_code"] == "invalid_pdf"


def test_scanned_page_uses_tesseract_ocr(monkeypatch, pdf_bytes):
    calls = []

    def fake_ocr(image, **kwargs):
        calls.append(kwargs)
        return "Texto reconhecido pelo OCR"

    monkeypatch.setattr("app.services.pdf_extractor.pytesseract.image_to_string", fake_ocr)
    extractor = PdfTextExtractor(10, 1000, "por+eng", 30)

    result = extractor.extract(pdf_bytes)

    assert result.text == "Texto reconhecido pelo OCR"
    assert result.extraction_method == "pymupdf+tesseract"
    assert result.ocr_pages == [1]
    assert calls == [{"lang": "por+eng", "timeout": 30}]


def test_openai_compatible_provider_requests_json_mode():
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='{"risks": []}'))]
        )

    client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    provider = OpenAICompatibleProvider(client, "test", "test-model")

    assert provider.generate("contract", "texto do documento") == '{"risks": []}'
    assert calls[0]["response_format"] == {"type": "json_object"}
    assert calls[0]["model"] == "test-model"
    assert "R$ 850,00" in calls[0]["messages"][0]["content"]
    assert "valores estimados" in calls[0]["messages"][0]["content"]


def test_openai_provider_requires_a_nonempty_api_key():
    with pytest.raises(ValidationError, match="OPENAI_API_KEY"):
        Settings(
            _env_file=None,
            llm_provider="openai",
            openai_api_key=SecretStr(""),
        )


def test_ollama_provider_uses_configured_openai_compatible_endpoint():
    settings = Settings(
        _env_file=None,
        llm_provider="ollama",
        llm_model="llama3.2",
        llm_base_url="http://ollama:11434/v1",
    )

    provider = build_llm_provider(settings)

    assert provider is not None
    assert provider.name == "ollama"
    assert provider.model == "llama3.2"
    assert str(provider.client.base_url).startswith("http://ollama:11434/v1")
    provider.close()
