"""Bearer-token authentication for HTTP mode.

How it works (like a servlet Filter in Spring):
  1. Every HTTP request passes through BearerAuthMiddleware first.
  2. /health is open so uptime monitors can reach it.
  3. Everything else needs the header   Authorization: Bearer <MCP_API_TOKEN>
     otherwise the client gets 401 and the MCP code never runs.

stdio mode does not use this file at all: it is a local process, not a network service.
"""

import hmac
import json

from starlette.types import ASGIApp, Receive, Scope, Send

PUBLIC_PATHS = {"/health"}


class BearerAuthMiddleware:
    def __init__(self, app: ASGIApp, token: str):
        if not token:
            raise ValueError("An API token is required for HTTP mode.")
        self.app = app
        self._token = token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Only guard HTTP requests (lifespan/startup events pass straight through).
        if scope["type"] != "http" or scope["path"] in PUBLIC_PATHS:
            await self.app(scope, receive, send)
            return

        headers = dict(scope["headers"])  # header names are lowercase bytes
        supplied = headers.get(b"authorization", b"")
        scheme, _, credential = supplied.partition(b" ")

        # compare_digest does a constant-time comparison (prevents timing attacks).
        if scheme.lower() == b"bearer" and hmac.compare_digest(credential.strip(), self._token):
            await self.app(scope, receive, send)
            return

        body = json.dumps({"error": "unauthorized", "detail": "Missing or invalid bearer token."}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b'Bearer realm="crm-mcp"'),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
