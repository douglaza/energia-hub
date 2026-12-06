#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
USERNAME="${USERNAME:-admin}"
DOCUMENT_ID="${DOCUMENT_ID:-}"

exec python3 - "$BASE_URL" "$USERNAME" "$DOCUMENT_ID" <<'PY'
import getpass
import json
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

base_url, username, document_id = sys.argv[1:]
base_url = base_url.rstrip("/")
password = getpass.getpass(f"Senha para {username}: ")

login_request = Request(
    f"{base_url}/login",
    data=urlencode({"username": username, "password": password}).encode(),
    headers={"Content-Type": "application/x-www-form-urlencoded"},
    method="POST",
)


def post_json(path, payload, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        f"{base_url}{path}",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=300) as response:
        return json.loads(response.read())


try:
    with urlopen(login_request, timeout=30) as response:
        login = json.loads(response.read())
    token = login.get("access_token")
    if not token:
        raise SystemExit("Login não retornou access token.")

    if not document_id:
        document_id = input("ID do documento PDF para indexar: ").strip()
    if not document_id.isdecimal() or int(document_id) < 1:
        raise SystemExit("Informe um ID de documento positivo.")

    print("Indexação:")
    print(json.dumps(post_json(
        f"/documents/{document_id}/index",
        {},
        token,
    ), ensure_ascii=False, indent=2))

    question = input("Pergunta RAG: ").strip()
    if not question:
        raise SystemExit("A pergunta não pode ficar vazia.")
    print("Resposta:")
    print(json.dumps(post_json(
        "/assistant/rag",
        {"question": question},
        token,
    ), ensure_ascii=False, indent=2))
except HTTPError as exc:
    detail = exc.read().decode("utf-8", errors="replace")
    raise SystemExit(f"Requisição falhou (HTTP {exc.code}): {detail}") from exc
PY
