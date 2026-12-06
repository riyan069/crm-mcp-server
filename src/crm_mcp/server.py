"""The MCP server: tools, resource, prompt, and the two ways to run it.

Written for the `mcp` 2.x SDK, where the old `FastMCP` class is called `MCPServer`.

Run it:
    python -m crm_mcp.server                      # stdio (default, for Claude Desktop/Code)
    python -m crm_mcp.server --transport http     # Streamable HTTP on /mcp (needs MCP_API_TOKEN)
"""

import argparse
import functools
import json
import os
import sys
from typing import Annotated, Any, Callable, Optional

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field, ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import db, models
from .auth import BearerAuthMiddleware
from .seed import seed_if_empty

mcp = MCPServer(
    name="Mini CRM",
    instructions=(
        "A small CRM. Use search_contacts to find people, create_deal / move_deal_stage to manage "
        "the pipeline, add_note / add_task to record follow-ups, and list_tasks_due to see what is due."
    ),
)


def friendly_errors(fn: Callable) -> Callable:
    """Turn validation/business errors into short messages the assistant can read and fix.

    ToolError is the SDK's way of saying "this failure is expected, show the message to the
    model". Any *unexpected* exception is hidden behind a generic message by the SDK, so
    stack traces never reach the client.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any):
        try:
            return fn(*args, **kwargs)
        except ValidationError as e:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in err['loc']) or 'input'}: {err['msg'].removeprefix('Value error, ')}"
                for err in e.errors()
            )
            raise ToolError(f"Invalid input - {problems}")
        except db.CRMError as e:
            raise ToolError(str(e))

    return wrapper


# ------------------------------------------------------------------ tools
@mcp.tool()
@friendly_errors
def add_contact(
    name: Annotated[str, Field(description="Full name of the contact")],
    email: Annotated[str, Field(description="Email address (must be unique)")],
    company: Annotated[Optional[str], Field(description="Company name")] = None,
    phone: Annotated[Optional[str], Field(description="Phone number")] = None,
) -> dict[str, Any]:
    """Create a new contact. Fails if a contact with the same email already exists."""
    data = models.ContactIn(name=name, email=email, company=company, phone=phone)
    return {"contact": db.add_contact(data.name, data.email, data.company, data.phone)}


@mcp.tool()
@friendly_errors
def search_contacts(
    query: Annotated[str, Field(description="Text to look for in name, email or company")],
    limit: Annotated[int, Field(description=f"Max results (1-{models.MAX_LIMIT})")] = models.DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Search contacts by name, email or company (case-insensitive, partial match)."""
    data = models.SearchIn(query=query, limit=limit)
    results = db.search_contacts(data.query, data.limit)
    return {"count": len(results), "contacts": results}


@mcp.tool()
@friendly_errors
def create_deal(
    contact_id: Annotated[int, Field(description="ID of an existing contact")],
    title: Annotated[str, Field(description="Short deal title")],
    value: Annotated[float, Field(description="Deal value in currency units (>= 0)")],
    stage: Annotated[models.Stage, Field(description="Pipeline stage")] = "New",
) -> dict[str, Any]:
    """Create a deal for a contact. Stages: New, Contacted, Qualified, Proposal, Won, Lost."""
    data = models.DealIn(contact_id=contact_id, title=title, value=value, stage=stage)
    return {"deal": db.create_deal(data.contact_id, data.title, data.value, data.stage)}


@mcp.tool()
@friendly_errors
def move_deal_stage(
    deal_id: Annotated[int, Field(description="ID of the deal")],
    stage: Annotated[models.Stage, Field(description="New stage")],
) -> dict[str, Any]:
    """Move a deal to another pipeline stage. Returns the deal and its previous stage."""
    data = models.StageMoveIn(deal_id=deal_id, stage=stage)
    return {"deal": db.move_deal_stage(data.deal_id, data.stage)}


@mcp.tool()
@friendly_errors
def add_note(
    text: Annotated[str, Field(description="Note text (max 2000 characters)")],
    contact_id: Annotated[Optional[int], Field(description="Attach the note to this contact...")] = None,
    deal_id: Annotated[Optional[int], Field(description="...or to this deal (give exactly one)")] = None,
) -> dict[str, Any]:
    """Add a note to a contact or to a deal. Provide exactly one of contact_id or deal_id."""
    data = models.NoteIn(contact_id=contact_id, deal_id=deal_id, text=text)
    return {"note": db.add_note(data.contact_id, data.deal_id, data.text)}


@mcp.tool()
@friendly_errors
def add_task(
    contact_id: Annotated[int, Field(description="ID of the contact this follow-up is for")],
    title: Annotated[str, Field(description="What needs to be done")],
    due_date: Annotated[str, Field(description="Due date as YYYY-MM-DD")],
) -> dict[str, Any]:
    """Create a follow-up task for a contact."""
    data = models.TaskIn(contact_id=contact_id, title=title, due_date=due_date)
    return {"task": db.add_task(data.contact_id, data.title, data.due_date)}


@mcp.tool()
@friendly_errors
def list_tasks_due(
    date: Annotated[Optional[str], Field(description="YYYY-MM-DD; defaults to today")] = None,
) -> dict[str, Any]:
    """List tasks due on or before a date (default today), so overdue tasks are included."""
    data = models.TasksDueIn(date=date)
    tasks = db.list_tasks_due(data.date, data.limit)
    return {"count": len(tasks), "tasks": tasks}


@mcp.tool()
@friendly_errors
def list_stale_deals(
    days: Annotated[int, Field(description="Days without any change (1-365)")] = 14,
) -> dict[str, Any]:
    """List open deals (not Won/Lost) that have not changed stage for N days. Oldest first."""
    data = models.StaleDealsIn(days=days)
    deals = db.list_stale_deals(data.days, data.limit)
    return {"count": len(deals), "deals": deals}


# --------------------------------------------------------------- resource
@mcp.resource("crm://pipeline-summary", mime_type="application/json")
def pipeline_summary() -> str:
    """Deal count and total value for each pipeline stage."""
    try:
        stages = db.pipeline_summary()
    except Exception as e:  # noqa: BLE001 - never leak internals
        raise ResourceError("Could not read the pipeline summary.") from e
    return json.dumps(
        {
            "stages": stages,
            "total_deals": sum(s["deal_count"] for s in stages),
            "total_value": round(sum(s["total_value"] for s in stages), 2),
        },
        indent=2,
    )


# ----------------------------------------------------------------- prompt
@mcp.prompt()
def weekly_followup_review() -> str:
    """A ready-made weekly review: overdue tasks and stale deals."""
    return (
        "You are my CRM assistant. Run a weekly follow-up review using the CRM tools:\n"
        "1. Call list_tasks_due (no date) and list every overdue or due-today task, oldest first.\n"
        "2. Call list_stale_deals with days=14 to find open deals with no recent movement.\n"
        "3. Read the crm://pipeline-summary resource for the overall pipeline picture.\n"
        "4. Reply with: (a) overdue tasks, (b) stale deals and why they may be stuck, "
        "(c) a short prioritized action list for this week.\n"
        "Do not create or change any records unless I ask you to."
    )


# ------------------------------------------------------------ HTTP wiring
def startup() -> None:
    """Create tables and (optionally) insert demo data."""
    db.init_db()
    if os.environ.get("CRM_SEED", "1") == "1":
        seed_if_empty()


async def health(_request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def create_http_app(token: str, allowed_hosts: Optional[list[str]] = None, host: str = "127.0.0.1") -> Starlette:
    """Build the ASGI app: MCP at /mcp, open /health, bearer auth in front of everything else."""
    security = None
    if allowed_hosts:  # opt-in DNS-rebinding protection for public hostnames
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[*allowed_hosts, *(f"{h}:*" for h in allowed_hosts)],
            allowed_origins=[f"https://{h}" for h in allowed_hosts],
        )
    elif host not in ("127.0.0.1", "localhost", "::1"):
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)

    app = mcp.streamable_http_app(host=host, transport_security=security)
    app.add_route("/health", health, methods=["GET"])
    app.add_middleware(BearerAuthMiddleware, token=token)
    return app


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Mini CRM MCP server")
    parser.add_argument("--transport", choices=["stdio", "http"], default=os.environ.get("MCP_TRANSPORT", "stdio"))
    parser.add_argument("--host", default=os.environ.get("MCP_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    args = parser.parse_args(argv)

    startup()

    if args.transport == "stdio":
        # stdout carries the MCP protocol, so anything we print must go to stderr.
        print("Mini CRM MCP server running on stdio", file=sys.stderr)
        mcp.run("stdio")
        return

    token = os.environ.get("MCP_API_TOKEN", "")
    if not token or token == "change-me":
        sys.exit("MCP_API_TOKEN is not set (or still 'change-me'). Refusing to start HTTP mode without a real token.")
    hosts = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    uvicorn.run(create_http_app(token, hosts, args.host), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
