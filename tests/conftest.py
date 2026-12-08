import os

import pytest

from alembic import command
from alembic.config import Config
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.security import hash_password
from app.domain.models import User
from app.domain.schemas import UserRole
from main import create_app

load_dotenv()


@pytest.fixture(scope="session")
def test_database_url():
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.fail("Set TEST_DATABASE_URL to a dedicated PostgreSQL test database.")
    if make_url(database_url).get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must point to PostgreSQL.")
    config = Config("alembic.ini")
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
    return database_url


@pytest.fixture(autouse=True)
def clean_test_database(test_database_url):
    engine = create_engine(test_database_url)
    with engine.begin() as connection:
        connection.execute(text(
            "TRUNCATE TABLE refresh_tokens, audit_logs, reviews, documents, users "
            "RESTART IDENTITY CASCADE"
        ))
    yield
    engine.dispose()


@pytest.fixture
def settings(tmp_path, test_database_url):
    return Settings(
        _env_file=None,
        database_url=test_database_url,
        upload_dir=tmp_path / "uploads",
        max_upload_bytes=1024,
        jwt_secret_key="test-signing-key-that-is-at-least-32-chars",
        llm_provider="disabled",
        rag_enabled=False,
        multi_agent_enabled=False,
        otel_enabled=False,
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as value:
        with value.app.state.session_factory() as session:
            session.add(User(
                username="test-admin",
                password_hash=hash_password("test-password-123"),
                role=UserRole.admin.value,
                is_active=True,
            ))
            session.commit()
        response = value.post(
            "/login",
            data={"username": "test-admin", "password": "test-password-123"},
        )
        assert response.status_code == 200
        value.headers.update({"Authorization": f"Bearer {response.json()['access_token']}"})
        yield value


@pytest.fixture
def user_token_factory(client):
    def create(username, role, password="test-password-123"):
        with client.app.state.session_factory() as session:
            session.add(User(
                username=username,
                password_hash=hash_password(password),
                role=UserRole(role).value,
                is_active=True,
            ))
            session.commit()
        response = client.post("/login", data={"username": username, "password": password})
        assert response.status_code == 200
        return response.json()

    return create


@pytest.fixture
def document(client):
    response = client.post('/documents', json={'title': 'Contrato Cemig 2027', 'document_type': 'contract'})
    assert response.status_code == 201
    document = response.json()
    for target_state in ("PROCESSING", "ANALYZED", "PENDING_REVIEW"):
        response = client.post(
            f"/documents/{document['id']}/workflow/transitions",
            json={"target_state": target_state},
        )
        assert response.status_code == 200
        document = response.json()
    return document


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
