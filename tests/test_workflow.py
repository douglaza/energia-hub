from concurrent.futures import ThreadPoolExecutor


def register_document(client):
    response = client.post(
        "/documents",
        json={"title": "Contrato workflow", "document_type": "contract"},
    )
    assert response.status_code == 201
    return response.json()


def transition(client, document_id, target_state, headers=None):
    return client.post(
        f"/documents/{document_id}/workflow/transitions",
        json={"target_state": target_state},
        headers=headers,
    )


def progress_to_review(client, document_id):
    for target_state in ("PROCESSING", "ANALYZED", "PENDING_REVIEW"):
        response = transition(client, document_id, target_state)
        assert response.status_code == 200
    return response.json()


def test_workflow_requires_sequential_transitions_and_human_decision(client):
    document = register_document(client)
    document_id = document["id"]
    assert document["status"] == "pending_review"
    assert document["workflow_state"] == "NEW"

    assert transition(client, document_id, "ANALYZED").status_code == 409
    assert client.post(
        f"/documents/{document_id}/review",
        json={"approved": True},
    ).status_code == 409
    assert client.get(f"/documents/{document_id}/reviews").json() == []

    progress_to_review(client, document_id)
    assert transition(client, document_id, "APPROVED").status_code == 409
    assert transition(client, document_id, "REJECTED").status_code == 409
    assert client.get(f"/documents/{document_id}").json()["status"] == "pending_review"

    reviewed = client.post(
        f"/documents/{document_id}/review",
        json={"approved": True},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "approved"
    assert reviewed.json()["workflow_state"] == "APPROVED"
    assert transition(client, document_id, "NEW").status_code == 409

    archived = transition(client, document_id, "ARCHIVED")
    assert archived.status_code == 200
    assert archived.json()["status"] == "approved"
    assert archived.json()["workflow_state"] == "ARCHIVED"
    assert transition(client, document_id, "NEW").status_code == 409

    events = client.get(
        "/audit-logs?event_type=workflow_transitioned&limit=10"
    ).json()
    document_events = [event for event in events if event["target_id"] == str(document_id)]
    assert [event["details"] for event in reversed(document_events)] == [
        {"from_state": "NEW", "to_state": "PROCESSING"},
        {"from_state": "PROCESSING", "to_state": "ANALYZED"},
        {"from_state": "ANALYZED", "to_state": "PENDING_REVIEW"},
        {"from_state": "APPROVED", "to_state": "ARCHIVED"},
    ]


def test_rejected_document_is_terminal(client):
    document = register_document(client)
    progress_to_review(client, document["id"])
    response = client.post(
        f"/documents/{document['id']}/review",
        json={"approved": False},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["workflow_state"] == "REJECTED"
    assert transition(client, document["id"], "PROCESSING").status_code == 409
    assert client.get(f"/documents/{document['id']}").json()["workflow_state"] == "REJECTED"


def test_only_admin_or_supervisor_can_archive(client, user_token_factory):
    document = register_document(client)
    progress_to_review(client, document["id"])
    assert client.post(
        f"/documents/{document['id']}/review",
        json={"approved": True},
    ).status_code == 200

    analyst_tokens = user_token_factory("workflow-analyst", "analyst")
    analyst_headers = {"Authorization": f"Bearer {analyst_tokens['access_token']}"}
    assert transition(
        client, document["id"], "ARCHIVED", headers=analyst_headers
    ).status_code == 403
    assert client.get(f"/documents/{document['id']}").json()["workflow_state"] == "APPROVED"

    supervisor_tokens = user_token_factory("workflow-supervisor", "supervisor")
    supervisor_headers = {"Authorization": f"Bearer {supervisor_tokens['access_token']}"}
    archived = transition(
        client, document["id"], "ARCHIVED", headers=supervisor_headers
    )
    assert archived.status_code == 200
    assert archived.json()["workflow_state"] == "ARCHIVED"


def test_competing_workflow_transitions_record_one_winner(client):
    document = register_document(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(
            lambda _: transition(client, document["id"], "PROCESSING").status_code,
            range(2),
        ))

    assert sorted(statuses) == [200, 409]
    current = client.get(f"/documents/{document['id']}").json()
    assert current["workflow_state"] == "PROCESSING"
    events = client.get("/audit-logs?event_type=workflow_transitioned").json()
    assert sum(event["target_id"] == str(document["id"]) for event in events) == 1


def test_invalid_workflow_input_is_rejected(client):
    document = register_document(client)
    response = transition(client, document["id"], "UNKNOWN")
    assert response.status_code == 422
    assert client.get(f"/documents/{document['id']}").json()["workflow_state"] == "NEW"
