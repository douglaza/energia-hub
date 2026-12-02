from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from app.core.database import build_database
from main import create_app


def decision(approved=True):
    return {'approved': approved, 'comments': 'Conferência manual concluída.'}


def test_sqlite_database_urls_are_rejected():
    with pytest.raises(ValueError, match="Only PostgreSQL"):
        build_database("sqlite:///:memory:")


def test_created_document_requires_human_review(document):
    assert document['status'] == 'pending_review'
    assert document['original_filename'] is None


def test_reading_never_approves_automatically(client, document):
    for _ in range(3):
        assert client.get(f"/documents/{document['id']}").json()['status'] == 'pending_review'
    assert client.get(f"/documents/{document['id']}/reviews").json() == []


def test_human_approval_is_persisted_with_audit(client, document):
    response = client.post(f"/documents/{document['id']}/review", json=decision())
    assert response.status_code == 200
    assert response.json()['status'] == 'approved'
    history = client.get(f"/documents/{document['id']}/reviews").json()
    assert len(history) == 1
    assert history[0]['approved'] is True
    assert history[0]['reviewer'] == 'test-admin'
    assert history[0]['reviewer_user_id'] == 1
    assert history[0]['comments'] == 'Conferência manual concluída.'
    audit = client.get('/audit-logs?event_type=review_approved').json()
    assert audit[0]['actor_username'] == 'test-admin'
    assert audit[0]['target_id'] == str(document['id'])


def test_human_rejection_is_persisted(client, document):
    assert client.post(f"/documents/{document['id']}/review", json=decision(False)).json()['status'] == 'rejected'
    assert client.get(f"/documents/{document['id']}/reviews").json()[0]['approved'] is False


def test_final_decision_cannot_be_overwritten(client, document):
    path = f"/documents/{document['id']}/review"
    assert client.post(path, json=decision()).status_code == 200
    assert client.post(path, json=decision(False)).status_code == 409
    assert client.get(f"/documents/{document['id']}").json()['status'] == 'approved'
    assert len(client.get(f"/documents/{document['id']}/reviews").json()) == 1


def test_competing_reviews_record_only_one_decision(client, document):
    path = f"/documents/{document['id']}/review"
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda approved: client.post(path, json=decision(approved)).status_code, [True, False]))
    assert sorted(statuses) == [200, 409]
    assert len(client.get(f"/documents/{document['id']}/reviews").json()) == 1
    assert len(client.get("/audit-logs?event_type=review_approved").json()) + len(
        client.get("/audit-logs?event_type=review_rejected").json()
    ) == 1


@pytest.mark.parametrize('payload', [
    {'title': '  ', 'document_type': 'contract'},
    {'title': 'Contrato', 'document_type': 'invalid'},
    {'title': 'Contrato', 'document_type': 'contract', 'status': 'approved'},
])
def test_invalid_document_payloads(client, payload):
    assert client.post('/documents', json=payload).status_code == 422
    assert client.get('/documents').json() == []


@pytest.mark.parametrize('payload', [
    {'approved': 'true'},
    {'approved': True, 'reviewer': 'Analista'},
    {},
])
def test_invalid_decision_leaves_document_pending(client, document, payload):
    assert client.post(f"/documents/{document['id']}/review", json=payload).status_code == 422
    assert client.get(f"/documents/{document['id']}").json()['status'] == 'pending_review'


def test_optional_comments(client, document):
    response = client.post(f"/documents/{document['id']}/review", json={'approved': True})
    assert response.status_code == 200
    assert client.get(f"/documents/{document['id']}/reviews").json()[0]['comments'] is None


@pytest.mark.parametrize('method,path', [('get', '/documents/999'), ('get', '/documents/999/reviews'),
                                          ('get', '/documents/999/file'), ('post', '/documents/999/review')])
def test_missing_document(client, method, path):
    response = client.post(path, json=decision()) if method == 'post' else client.get(path)
    assert response.status_code == 404


def test_filters_and_pagination(client, document):
    second = client.post('/documents', json={'title': 'Laudo técnico', 'document_type': 'technical_report'}).json()
    client.post(f"/documents/{document['id']}/review", json=decision())
    assert [d['id'] for d in client.get('/documents?status=pending_review').json()] == [second['id']]
    assert [d['id'] for d in client.get('/documents?status=approved').json()] == [document['id']]
    assert len(client.get('/documents?limit=1').json()) == 1
    assert client.get('/documents?limit=101').status_code == 422
    assert client.get('/documents?offset=-1').status_code == 422


def upload(client, content, name='contrato.pdf'):
    return client.post('/documents/upload', data={'title': 'Contrato real', 'document_type': 'contract'},
                       files={'file': (name, content, 'application/pdf')})


def test_pdf_upload_download_review_and_restart(client, settings, pdf_bytes):
    response = upload(client, pdf_bytes)
    assert response.status_code == 201
    identifier = response.json()['id']
    assert response.json()['status'] == 'pending_review'
    assert client.get('/audit-logs?event_type=document_uploaded').json()[0]['actor_username'] == 'test-admin'
    assert client.get(f'/documents/{identifier}/file').content == pdf_bytes
    assert client.post(f'/documents/{identifier}/review', json=decision()).status_code == 200
    with TestClient(create_app(settings)) as restarted:
        login = restarted.post(
            "/login",
            data={"username": "test-admin", "password": "test-password-123"},
        )
        assert login.status_code == 200
        restarted.headers.update({"Authorization": f"Bearer {login.json()['access_token']}"})
        assert restarted.get(f'/documents/{identifier}').json()['status'] == 'approved'
        assert restarted.get(f'/documents/{identifier}/file').content == pdf_bytes
        assert len(restarted.get(f'/documents/{identifier}/reviews').json()) == 1


def test_upload_cannot_escape_storage_directory(client, settings, pdf_bytes):
    response = upload(client, pdf_bytes, '../../contrato.pdf')
    assert response.status_code == 201
    assert response.json()['original_filename'] == 'contrato.pdf'
    files = list(settings.upload_dir.iterdir())
    assert len(files) == 1
    assert files[0].parent == settings.upload_dir
    assert files[0].name != 'contrato.pdf'


@pytest.mark.parametrize('content,name,expected', [(b'', 'vazio.pdf', 422),
    (b'not a pdf', 'falso.pdf', 415), (b'%PDF-1.4\n', 'arquivo.txt', 415),
    (b'%PDF-' + b'x' * 1024, 'grande.pdf', 413)])
def test_invalid_upload_leaves_no_file_or_record(client, settings, content, name, expected):
    assert upload(client, content, name).status_code == expected
    assert list(settings.upload_dir.iterdir()) == []
    assert client.get('/documents').json() == []


def test_registration_without_file_returns_404_for_download(client, document):
    assert client.get(f"/documents/{document['id']}/file").status_code == 404


def test_openapi_and_health(client):
    assert client.get('/health').json() == {'status': 'ok', 'version': '0.1.0'}
    spec = client.get('/openapi.json').json()
    assert spec['info']['title'] == 'EnergIA Document Review Hub'
    assert '/documents/{document_id}/review' in spec['paths']
    assert spec['components']['schemas']['HumanReview']['properties']['approved']['type'] == 'boolean'
