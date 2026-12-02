import app.cli as cli
from app.domain.schemas import UserRole


def authorization(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_document_routes_require_authentication(client):
    response = client.get("/documents", headers={"Authorization": ""})
    assert response.status_code == 401


def test_analyst_can_register_but_cannot_review_or_read_audit(client, user_token_factory):
    analyst = authorization(user_token_factory("analyst-one", "analyst"))
    created = client.post(
        "/documents",
        json={"title": "Contrato para análise", "document_type": "contract"},
        headers=analyst,
    )
    assert created.status_code == 201
    document_id = created.json()["id"]

    assert client.post(
        f"/documents/{document_id}/review",
        json={"approved": True},
        headers=analyst,
    ).status_code == 403
    assert client.get("/audit-logs", headers=analyst).status_code == 403
    assert client.get(f"/documents/{document_id}", headers=analyst).json()["status"] == "pending_review"


def test_supervisor_can_review_and_query_audit(client, user_token_factory, document):
    supervisor = authorization(user_token_factory("supervisor-one", "supervisor"))
    decision = client.post(
        f"/documents/{document['id']}/review",
        json={"approved": False, "comments": "Revisão necessária."},
        headers=supervisor,
    )
    assert decision.status_code == 200
    assert decision.json()["status"] == "rejected"

    audit = client.get("/audit-logs?event_type=review_rejected", headers=supervisor)
    assert audit.status_code == 200
    assert audit.json()[0]["actor_username"] == "supervisor-one"


def test_login_and_refresh_token_rotation(client):
    failed = client.post("/login", data={"username": "test-admin", "password": "wrong-password"})
    assert failed.status_code == 401

    logged_in = client.post(
        "/login",
        data={"username": "test-admin", "password": "test-password-123"},
    )
    assert logged_in.status_code == 200
    first_tokens = logged_in.json()
    rotated = client.post("/refresh", json={"refresh_token": first_tokens["refresh_token"]})
    assert rotated.status_code == 200

    assert client.post(
        "/refresh", json={"refresh_token": first_tokens["refresh_token"]}
    ).status_code == 401
    assert client.get(
        "/documents",
        headers=authorization(rotated.json()),
    ).status_code == 200
    assert client.post(
        "/refresh", json={"refresh_token": first_tokens["access_token"]}
    ).status_code == 401


def test_login_failures_are_audited_and_credentials_are_not_returned(client):
    response = client.post("/login", data={"username": "unknown", "password": "bad"})
    assert response.status_code == 401
    assert "access_token" not in response.json()

    events = client.get("/audit-logs?event_type=login_failed").json()
    assert events[0]["details"] == {"username": "unknown"}


def test_cli_creates_users_without_public_registration(client, settings, monkeypatch):
    monkeypatch.setattr(cli, "Settings", lambda: settings)
    monkeypatch.setattr(cli.sys, "argv", [
        "app.cli", "create-user", "--username", "cli-analyst", "--role", "analyst"
    ])
    answers = iter(("secure-test-password", "secure-test-password"))
    monkeypatch.setattr(cli, "getpass", lambda _: next(answers))

    assert cli.main() == 0
    response = client.post(
        "/login",
        data={"username": "cli-analyst", "password": "secure-test-password"},
    )
    assert response.status_code == 200
    assert client.get("/audit-logs?event_type=user_created").json()[0]["details"] == {
        "username": "cli-analyst",
        "role": UserRole.analyst.value,
    }
