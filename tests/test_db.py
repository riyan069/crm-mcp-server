"""Tests for the database layer and the seed data."""

from datetime import date, timedelta

import pytest

from crm_mcp import db, seed


def make_contact(email="a@example.com", name="Ann"):
    return db.add_contact(name, email, None, None)


def test_add_contact_and_reject_duplicate_email():
    make_contact("dup@example.com")
    with pytest.raises(db.CRMError, match="already exists"):
        make_contact("DUP@example.com")  # different case is still a duplicate


def test_search_matches_name_email_company_and_respects_limit():
    db.add_contact("Zed Zebra", "zed@example.com", "Stripes Inc", None)
    for i in range(5):
        make_contact(f"u{i}@example.com", f"User {i}")
    assert [c["name"] for c in db.search_contacts("stripes", 10)] == ["Zed Zebra"]
    assert len(db.search_contacts("example.com", 3)) == 3  # limit is applied


def test_search_treats_sql_wildcards_and_quotes_as_plain_text():
    make_contact("safe@example.com")
    assert db.search_contacts("%", 10) == []  # '%' is not a wildcard
    assert db.search_contacts("'; DROP TABLE contacts; --", 10) == []
    assert len(db.search_contacts("safe", 10)) == 1  # table still intact


def test_create_deal_requires_existing_contact_and_valid_stage():
    with pytest.raises(db.CRMError, match="Contact 99 not found"):
        db.create_deal(99, "Deal", 10, "New")
    c = make_contact()
    with pytest.raises(db.CRMError, match="Invalid stage"):
        db.create_deal(c["id"], "Deal", 10, "Maybe")


def test_move_deal_stage_and_pipeline_summary():
    c = make_contact()
    d = db.create_deal(c["id"], "Big deal", 1000, "New")
    moved = db.move_deal_stage(d["id"], "Won")
    assert moved["stage"] == "Won" and moved["previous_stage"] == "New"
    summary = {s["stage"]: s for s in db.pipeline_summary()}
    assert summary["Won"] == {"stage": "Won", "deal_count": 1, "total_value": 1000.0}
    assert summary["New"]["deal_count"] == 0  # empty stages are still listed
    with pytest.raises(db.CRMError, match="Deal 42 not found"):
        db.move_deal_stage(42, "Won")


def test_notes_need_a_real_target():
    c = make_contact()
    d = db.create_deal(c["id"], "D", 1, "New")
    assert db.add_note(c["id"], None, "hello")["contact_id"] == c["id"]
    assert db.add_note(None, d["id"], "deal note")["deal_id"] == d["id"]
    with pytest.raises(db.CRMError, match="not found"):
        db.add_note(None, 999, "orphan")


def test_tasks_due_includes_overdue_and_excludes_future():
    c = make_contact()
    today = date.today()
    db.add_task(c["id"], "overdue", (today - timedelta(days=3)).isoformat())
    db.add_task(c["id"], "today", today.isoformat())
    db.add_task(c["id"], "future", (today + timedelta(days=5)).isoformat())
    titles = [t["title"] for t in db.list_tasks_due(None, 10)]
    assert titles == ["overdue", "today"]  # oldest first, future excluded


def test_seed_runs_once_and_is_clearly_fake():
    assert seed.seed_if_empty() is True
    assert seed.seed_if_empty() is False  # second run does nothing
    contacts = db.search_contacts("example.com", 50)
    assert len(contacts) == 10
    assert all(c["email"].endswith("@example.com") for c in contacts)
    assert len(db.list_stale_deals(14, 50)) > 0
