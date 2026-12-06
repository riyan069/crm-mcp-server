"""Tests that call the MCP tools the way a real client does (in-memory, no network)."""

import asyncio
import json

from mcp import Client

from crm_mcp.server import mcp


def call(tool: str, args: dict):
    """Call a tool through a real MCP client session and return the result."""

    async def run():
        async with Client(mcp) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(run())


def test_all_expected_tools_are_listed():
    async def run():
        async with Client(mcp) as client:
            return {t.name for t in (await client.list_tools()).tools}

    assert {"add_contact", "search_contacts", "create_deal", "move_deal_stage",
            "add_note", "add_task", "list_tasks_due"} <= asyncio.run(run())


def test_add_contact_then_duplicate_gives_clear_error():
    ok = call("add_contact", {"name": "Test Person", "email": "t@example.com"})
    assert not ok.is_error and ok.structured_content["contact"]["email"] == "t@example.com"
    dup = call("add_contact", {"name": "Other", "email": "t@example.com"})
    assert dup.is_error and "already exists" in dup.content[0].text
    assert "Traceback" not in dup.content[0].text


def test_invalid_email_is_rejected_with_readable_message():
    r = call("add_contact", {"name": "Bad", "email": "not-an-email"})
    assert r.is_error and "email" in r.content[0].text


def test_invalid_stage_is_rejected():
    call("add_contact", {"name": "A", "email": "a@example.com"})
    r = call("create_deal", {"contact_id": 1, "title": "X", "value": 10, "stage": "Maybe"})
    assert r.is_error and "Qualified" in r.content[0].text  # message lists valid stages
    deal = call("create_deal", {"contact_id": 1, "title": "X", "value": 10})
    assert deal.structured_content["deal"]["stage"] == "New"  # default stage
    bad_move = call("move_deal_stage", {"deal_id": 1, "stage": "Done"})
    assert bad_move.is_error


def test_search_tool_finds_and_caps_results():
    for i in range(4):
        call("add_contact", {"name": f"Searchable {i}", "email": f"s{i}@example.com"})
    r = call("search_contacts", {"query": "searchable", "limit": 2})
    assert r.structured_content["count"] == 2
    too_big = call("search_contacts", {"query": "searchable", "limit": 5000})
    assert too_big.is_error  # limit is capped at 50


def test_note_needs_exactly_one_target_and_task_date_is_validated():
    call("add_contact", {"name": "A", "email": "a@example.com"})
    assert call("add_note", {"text": "x"}).is_error
    assert call("add_note", {"text": "x", "contact_id": 1, "deal_id": 1}).is_error
    assert not call("add_note", {"text": "x", "contact_id": 1}).is_error
    assert call("add_task", {"contact_id": 1, "title": "T", "due_date": "31/12/2026"}).is_error
    assert not call("add_task", {"contact_id": 1, "title": "T", "due_date": "2020-01-01"}).is_error
    assert call("list_tasks_due", {}).structured_content["count"] == 1


def test_pipeline_resource_and_prompt():
    call("add_contact", {"name": "A", "email": "a@example.com"})
    call("create_deal", {"contact_id": 1, "title": "D", "value": 250, "stage": "Proposal"})

    async def run():
        async with Client(mcp) as client:
            res = await client.read_resource("crm://pipeline-summary")
            prompt = await client.get_prompt("weekly_followup_review")
            return res, prompt

    res, prompt = asyncio.run(run())
    data = json.loads(res.contents[0].text)
    proposal = next(s for s in data["stages"] if s["stage"] == "Proposal")
    assert proposal["deal_count"] == 1 and proposal["total_value"] == 250
    assert "list_tasks_due" in prompt.messages[0].content.text
