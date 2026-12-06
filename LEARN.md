# LEARN.md: MCP in plain language, and how this repo uses it

## What is MCP?

**Model Context Protocol (MCP)** is an open standard that lets an AI application talk to outside systems in one consistent way. Think of it as "USB-C for AI tools": instead of writing a custom integration for every assistant, you write one MCP server and any MCP-capable client can use it. For a Spring Boot developer: an MCP server is like a REST API, except the contract is standardized and designed so an LLM can discover and call it by itself.

### The pieces

- **Server**: your program. It exposes capabilities. Here: the CRM.
- **Client**: the AI app that connects to servers (Claude Desktop, Claude Code, the MCP Inspector, or my `scripts/check_server.py`). The client lists what the server offers and the model decides what to call.
- **Tools**: *actions* the model can invoke, such as `add_contact`. Each has a name, a description and a typed input schema. The model chooses to call them. Like POST endpoints.
- **Resources**: *read-only data* the client can load as context, addressed by a URI, such as `crm://pipeline-summary`. Like GET endpoints with no side effects.
- **Prompts**: *reusable templates* a user picks, such as `weekly_followup_review`. They save you retyping a good instruction.

### Two transports (how client and server talk)

- **stdio**: the client launches your server as a child process and talks over stdin/stdout. Local only, no network, so no token needed (the OS user already owns the process). Great for Claude Desktop/Code on your own machine. Gotcha: never `print()` to stdout, it corrupts the protocol (this repo logs to stderr).
- **Streamable HTTP**: the server is a normal web service with one endpoint (`/mcp`). Clients POST JSON-RPC messages to it. This is how you deploy a *remote* server that many people or machines can use.

### Why auth matters

A remote MCP server can *change data on behalf of an AI*. Anyone who can reach the URL could read or modify your CRM unless you check who they are. Here HTTP mode requires a bearer token and returns `401` otherwise. Also: validate every input (the model can send wrong or hostile arguments, including by prompt injection from data it read), use parameterized SQL, cap result sizes, and never put secrets in git.

## Concept to file map

| Concept | Where in this repo |
|---|---|
| Server object, tool definitions, resource, prompt | `src/crm_mcp/server.py` |
| Tool input validation (like `@Valid` DTOs) | `src/crm_mcp/models.py` |
| Business logic + parameterized SQL | `src/crm_mcp/db.py` |
| Bearer-token auth (like a servlet filter) | `src/crm_mcp/auth.py` |
| Demo data on first run | `src/crm_mcp/seed.py` |
| stdio vs HTTP selection (`--transport`, `MCP_TRANSPORT`) | `main()` in `server.py` |
| `/health` endpoint | `create_http_app()` in `server.py` |
| Tests (db, tools via a real MCP client, HTTP 401/200) | `tests/` |
| Smoke test against a running/live server | `scripts/check_server.py` |
| Container + deploy | `Dockerfile`, `render.yaml` |
| Secrets handling | `.env.example`, `.gitignore`, Render `sync: false` |

**SDK note:** this project uses `mcp` 2.x. Older tutorials use `FastMCP` from `mcp.server.fastmcp`; in 2.x it is `MCPServer` from `mcp.server.mcpserver`. If you read old examples, expect small API differences.

## 10 questions you may be asked

**1. What is MCP and why use it instead of a normal REST API?**
It standardizes how AI apps discover and call tools, so one server works with many clients and the model can read tool descriptions and schemas itself. A REST API still works, but each assistant would need custom glue.

**2. What is the difference between a tool, a resource and a prompt?**
Tools do things (can have side effects, model-controlled). Resources are read-only context identified by a URI. Prompts are user-selected templates. In this project: `add_contact` / `crm://pipeline-summary` / `weekly_followup_review`.

**3. Why two transports?**
stdio is simplest and safest for local use because nothing listens on a network. Streamable HTTP is needed when the server runs elsewhere, as on Render. One codebase serves both; a flag picks which.

**4. How is the remote server secured?**
Bearer token from an environment variable, checked in middleware before any MCP code runs (401 otherwise), compared in constant time, `/health` the only open path, HTTPS from the host. It is one shared token, which is fine for a demo but not per-user auth.

**5. How do you stop SQL injection or bad input from the model?**
Every query uses `?` placeholders, never string concatenation. Inputs are validated by pydantic models first (lengths, email shape, ISO dates, stage whitelist, non-negative finite values), and LIKE wildcards are escaped. There are tests that try `'; DROP TABLE contacts; --`.

**6. What happens when a tool fails?**
Expected problems (duplicate email, unknown deal) raise a `ToolError` with a clear message the model can read and correct. Unexpected exceptions are hidden behind a generic message by the SDK, so stack traces never reach the client.

**7. How did you test it?**
17 pytest tests: the DB layer, the tools called through a real in-memory MCP client, and an HTTP test confirming 401 without or with a wrong token and 200 with the right one. I also ran the server over HTTP, in Docker, and over stdio and called it with a real MCP client.

**8. What are the limits of this project?**
Shared token, no user accounts or roles, SQLite on ephemeral storage (resets on redeploy), no rate limiting, no way to complete or delete tasks. It demonstrates MCP design and deployment, not a full CRM.

**9. How would you take it to production?**
OAuth 2.1 or per-user tokens, a managed Postgres, migrations, rate limiting and audit logging, structured logs/metrics, secrets in a manager, and a paid always-on instance so it does not sleep.

**10. Did you write this yourself?**
Honest answer: I built it with AI assistance (Claude Code) and then read, ran and tested it. I can explain each file in the table above and why it is written that way. I was new to MCP going in, and one thing I learned is that the SDK's API changed between 1.x and 2.x, so I checked the current docs instead of relying on older examples.
