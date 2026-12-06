"""HTTP mode: no token -> 401, correct token -> 200. /health is always open."""

from starlette.testclient import TestClient

from crm_mcp.server import create_http_app

TOKEN = "test-token-123"

# A minimal MCP "initialize" request (what every client sends first).
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "0"},
    },
}
BASE_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def test_http_requires_bearer_token():
    app = create_http_app(TOKEN)
    # base_url matters: the SDK only accepts localhost Host headers when bound to localhost.
    with TestClient(app, base_url="http://localhost:8000") as client:  # `with` runs app startup
        # no token -> 401
        r = client.post("/mcp", json=INIT, headers=BASE_HEADERS)
        assert r.status_code == 401
        assert r.headers["www-authenticate"].startswith("Bearer")

        # wrong token -> 401
        r = client.post("/mcp", json=INIT, headers={**BASE_HEADERS, "Authorization": "Bearer nope"})
        assert r.status_code == 401

        # right token -> 200
        r = client.post("/mcp", json=INIT, headers={**BASE_HEADERS, "Authorization": f"Bearer {TOKEN}"})
        assert r.status_code == 200, r.text


def test_health_is_open_without_token():
    with TestClient(create_http_app(TOKEN), base_url="http://localhost:8000") as client:
        r = client.get("/health")
        assert r.status_code == 200 and r.json() == {"status": "ok"}
