# Mini CRM MCP Server

An [MCP](https://modelcontextprotocol.io) (Model Context Protocol) server for a small SaaS-style CRM. It lets an AI assistant such as Claude manage **contacts, deals, notes and follow-up tasks** through typed, validated tools. It runs locally over **stdio** or remotely over **Streamable HTTP** with bearer-token auth, and ships with tests, a Dockerfile and a Render blueprint.

I built it as a compact, readable example of a production-minded MCP server: small surface area, strict input validation, parameterized SQL, capped results, clear error messages, and a real deploy path.

> Built with AI assistance (Claude Code), then reviewed and tested by me.

## Tools, resource and prompt

| Name | Type | What it does |
|------|------|--------------|
| `add_contact(name, email, company?, phone?)` | tool | Create a contact. Rejects duplicate emails (case-insensitive). |
| `search_contacts(query, limit=10)` | tool | Partial, case-insensitive search over name, email, company. Max 50 results. |
| `create_deal(contact_id, title, value, stage="New")` | tool | Create a deal. Stages: New, Contacted, Qualified, Proposal, Won, Lost. |
| `move_deal_stage(deal_id, stage)` | tool | Move a deal; returns the previous stage too. |
| `add_note(text, contact_id?, deal_id?)` | tool | Attach a note to exactly one contact or deal. |
| `add_task(contact_id, title, due_date)` | tool | Follow-up task; `due_date` is `YYYY-MM-DD`. |
| `list_tasks_due(date?)` | tool | Tasks due on or before `date` (default today), so overdue tasks show up. |
| `list_stale_deals(days=14)` | tool | Extra helper: open deals untouched for N days (powers the weekly review). |
| `crm://pipeline-summary` | resource | Deal count and total value per stage (JSON). |
| `weekly_followup_review` | prompt | Template asking the assistant to review overdue tasks and stale deals. |

On first run the database is seeded with 10 clearly fake contacts (`@example.com`) and deals.

## Architecture

```
 Claude Desktop / Claude Code / any MCP client
        |                         |
   stdio (local)        Streamable HTTP  POST /mcp
        |                  Authorization: Bearer <MCP_API_TOKEN>
        |                         |
        |              +----------------------+
        |              | auth.py  (401 check) |   GET /health stays open
        |              +----------+-----------+
        v                         v
   +------------------------------------------+
   | server.py  tools / resource / prompt     |
   |   models.py  pydantic input validation   |
   |   db.py      parameterized SQL (sqlite3) |
   +---------------------+--------------------+
                         v
                  SQLite file (data/crm.db)   <- seed.py fills it on first run
```

Files: `src/crm_mcp/{server,db,models,auth,seed}.py`, `tests/`, `scripts/check_server.py` (smoke test for a running server).

## Running locally

Requires Python 3.11+. This project uses the **`mcp` 2.x** SDK, where `FastMCP` was renamed `MCPServer`.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export PYTHONPATH=src            # Windows PowerShell: $env:PYTHONPATH="src"
```

**stdio** (default, what Claude Desktop/Code launch for you):

```bash
python -m crm_mcp.server
```

**Streamable HTTP** (needs a token; the server refuses to start without one):

```bash
export MCP_API_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
python -m crm_mcp.server --transport http --port 8000     # MCP endpoint: http://127.0.0.1:8000/mcp
```

Select the transport with `--transport stdio|http` or `MCP_TRANSPORT`. See `.env.example` for all settings. Copy it to `.env` for your own use; `.env` is git-ignored.

Check a running server (local or live) with the included script:

```bash
MCP_API_TOKEN=... python scripts/check_server.py http://127.0.0.1:8000
```

You can also use the MCP Inspector: `npx @modelcontextprotocol/inspector`, choose *Streamable HTTP*, URL `http://127.0.0.1:8000/mcp`, and add the header `Authorization: Bearer <token>`.

Run the tests: `pytest`.

## Connecting from Claude

**Claude Code, remote/HTTP:**

```bash
claude mcp add --transport http crm https://YOUR-APP.onrender.com/mcp \
  --header "Authorization: Bearer YOUR_TOKEN"
```

**Claude Code, local stdio:**

```bash
claude mcp add crm -e PYTHONPATH=/ABSOLUTE/PATH/crm-mcp-server/src \
  -- /ABSOLUTE/PATH/crm-mcp-server/.venv/bin/python -m crm_mcp.server
```

**Claude Desktop, local stdio**: edit `claude_desktop_config.json` (Settings > Developer > Edit Config):

```json
{
  "mcpServers": {
    "crm": {
      "command": "/ABSOLUTE/PATH/crm-mcp-server/.venv/bin/python",
      "args": ["-m", "crm_mcp.server"],
      "env": { "PYTHONPATH": "/ABSOLUTE/PATH/crm-mcp-server/src" }
    }
  }
}
```

**Claude Desktop, remote with a bearer token**: the config file launches local processes, so bridge to the remote server with `mcp-remote` (requires Node):

```json
{
  "mcpServers": {
    "crm-remote": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://YOUR-APP.onrender.com/mcp",
               "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer YOUR_TOKEN" }
    }
  }
}
```

Restart Claude Desktop afterwards. (The Desktop configs above follow the documented format but I could only test the server itself with Claude Code and a Python client, not the Desktop UI.)

## Docker

```bash
docker build -t crm-mcp-server .
docker run --rm -p 8000:8000 -e MCP_API_TOKEN=pick-a-long-random-token crm-mcp-server
curl http://localhost:8000/health        # {"status":"ok"}
```

The image is `python:3.12-slim`, runs as a non-root user (uid 10001), has a `HEALTHCHECK`, and never contains the token.

## Deploying to Render (free tier)

1. Push this repo to GitHub (done if you are reading this there).
2. In Render: **New +** > **Blueprint** > connect GitHub > pick this repo. Render reads `render.yaml`.
3. When prompted for `MCP_API_TOKEN`, paste a long random value (generate one with `python -c "import secrets; print(secrets.token_urlsafe(32))"`) and keep a copy.
4. Click **Apply**. After the build, your URL is `https://<service>.onrender.com`. Verify `https://<service>.onrender.com/health`.
5. Connect with the Claude Code command above, using `/mcp` and your token.

**Free-tier caveats:** the service sleeps after ~15 minutes without traffic, so the first request can take 30-60 seconds. The SQLite file lives on the container's ephemeral disk, so **data resets on every redeploy or restart** and is re-seeded with the demo data. That is fine for a demo and not for real data.

## Security notes

- HTTP mode requires `Authorization: Bearer <MCP_API_TOKEN>`; anything else gets `401`. The comparison is constant-time. `/health` is the only open path and reveals nothing.
- The token is read from the environment only. HTTP mode refuses to start if it is missing. `.env` is git-ignored; only `.env.example` is committed. Rotate the token in the Render dashboard if it leaks.
- All SQL uses `?` placeholders; user text is never concatenated into SQL (LIKE wildcards are escaped).
- Inputs are validated with pydantic (lengths, email format, dates, finite non-negative values, stage whitelist). Result sizes are capped at 50.
- Expected errors become short messages; unexpected exceptions are hidden behind a generic message instead of a stack trace.
- The container runs as a non-root user. Use HTTPS in front of any real deployment (Render provides it).
- On localhost the SDK's DNS-rebinding protection is on. For a public hostname you can set `MCP_ALLOWED_HOSTS`.

## Limitations

- One shared bearer token, no per-user accounts, roles or audit log; it is not multi-tenant.
- SQLite on ephemeral storage; no migrations, no update/delete tools for contacts, no way to mark tasks complete.
- No rate limiting. Single-instance only.
- Built for demonstration; it is not a hardened production CRM.

## Live demo

> **URL:** _add your Render URL here_ (`https://<service>.onrender.com/mcp`)
> The demo token is shared privately, not in this repo.
