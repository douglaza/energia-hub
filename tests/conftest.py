import pytest
from fastapi.testclient import TestClient
from app.core.config import Settings
from main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(database_url=f"sqlite:///{tmp_path / 'test.db'}", upload_dir=tmp_path / "uploads", max_upload_bytes=1024)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as value:
        yield value


@pytest.fixture
def document(client):
    response = client.post('/documents', json={'title': 'Contrato Cemig 2027', 'document_type': 'contract'})
    assert response.status_code == 201
    return response.json()


@pytest.fixture
def pdf_bytes():
    # A real, minimal single-page PDF, including its cross-reference table.
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>']
    content = b'%PDF-1.4\n'
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(content))
        content += f'{number} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(content)
    content += b'xref\n0 4\n0000000000 65535 f \n'
    content += b''.join(f'{offset:010} 00000 n \n'.encode() for offset in offsets[1:])
    content += f'trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return content
