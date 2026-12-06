"""Smoke-check a running HTTP server (local or live). Prints what it finds.

    MCP_API_TOKEN=... python scripts/check_server.py http://127.0.0.1:8000
    MCP_API_TOKEN=... python scripts/check_server.py https://your-app.onrender.com

It does NOT write a lot of data: it adds one contact (unique email per run), one deal and one task.
"""

import asyncio
import json
import os
import sys
import time

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main(base: str, token: str) -> int:
    base = base.rstrip("/")

    # 1. Plain HTTP checks: /health is open, /mcp is protected.
    async with httpx2.AsyncClient(timeout=60) as http:
        health = await http.get(f"{base}/health")
        print(f"GET /health                      -> {health.status_code} {health.text}")
        noauth = await http.post(f"{base}/mcp", json={})
        print(f"POST /mcp without token          -> {noauth.status_code}")
        bad = await http.post(f"{base}/mcp", json={}, headers={"Authorization": "Bearer wrong"})
        print(f"POST /mcp with wrong token       -> {bad.status_code}")
    if (health.status_code, noauth.status_code, bad.status_code) != (200, 401, 401):
        print("FAIL: unexpected status codes")
        return 1

    # 2. A real MCP session with the right token.
    http_client = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60)
    async with Client(streamable_http_client(f"{base}/mcp", http_client=http_client)) as client:
        tools = await client.list_tools()
        print("\nTools:", ", ".join(t.name for t in tools.tools))

        found = await client.call_tool("search_contacts", {"query": "alice"})
        print("\nsearch_contacts('alice') ->", json.dumps(found.structured_content, indent=2))

        email = f"check.{int(time.time())}@example.com"
        added = await client.call_tool("add_contact", {"name": "Check Script", "email": email, "company": "Test Co"})
        contact_id = added.structured_content["contact"]["id"]
        print("\nadd_contact ->", json.dumps(added.structured_content["contact"]))

        dup = await client.call_tool("add_contact", {"name": "Again", "email": email})
        print("add_contact (duplicate) -> is_error:", dup.is_error, "|", dup.content[0].text)

        deal = await client.call_tool("create_deal", {"contact_id": contact_id, "title": "Check deal", "value": 1234.5})
        print("\ncreate_deal ->", json.dumps(deal.structured_content["deal"]))
        moved = await client.call_tool("move_deal_stage", {"deal_id": deal.structured_content["deal"]["id"], "stage": "Qualified"})
        print("move_deal_stage ->", json.dumps(moved.structured_content["deal"]))

        due = await client.call_tool("list_tasks_due", {})
        print("\nlist_tasks_due ->", json.dumps(due.structured_content, indent=2)[:700])

        summary = await client.read_resource("crm://pipeline-summary")
        print("\nResource crm://pipeline-summary:\n" + summary.contents[0].text)

        prompts = await client.list_prompts()
        print("Prompts:", [p.name for p in prompts.prompts])
    await http_client.aclose()
    print("\nOK: all checks passed")
    return 0


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    api_token = os.environ.get("MCP_API_TOKEN")
    if not api_token:
        sys.exit("Set MCP_API_TOKEN first.")
    sys.exit(asyncio.run(main(url, api_token)))
