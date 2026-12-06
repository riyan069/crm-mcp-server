"""Demo data. Everything here is obviously fake (example.com emails, 555-01xx phones).

Runs only when the contacts table is empty, so it never overwrites real data.
Dates are relative to "today" so the demo always has overdue tasks and stale deals.
"""

from datetime import date, datetime, timedelta, timezone

from . import db

# (name, email, company, phone)
CONTACTS = [
    ("Alice Demo", "alice.demo@example.com", "Acme Fakery Ltd", "+1-555-0101"),
    ("Bob Sample", "bob.sample@example.com", "Globex Pretend Inc", "+1-555-0102"),
    ("Carol Testwell", "carol.testwell@example.com", "Initech Imaginary", "+1-555-0103"),
    ("Dev Placeholder", "dev.placeholder@example.com", "Umbrella Mockups", "+1-555-0104"),
    ("Eve Fictional", "eve.fictional@example.com", "Hooli Make-Believe", "+1-555-0105"),
    ("Frank Example", "frank.example@example.com", "Stark Samples LLC", "+1-555-0106"),
    ("Grace Mockson", "grace.mockson@example.com", "Wayne Dummy Corp", "+1-555-0107"),
    ("Hiro Notreal", "hiro.notreal@example.com", "Wonka Fakeworks", None),
    ("Ivy Sandbox", "ivy.sandbox@example.com", "Pied Piper Pretend", "+1-555-0109"),
    ("Jack Dummy", "jack.dummy@example.com", None, "+1-555-0110"),
]

# (contact index, title, value, stage, days since last update)
DEALS = [
    (0, "Website redesign", 12000, "Proposal", 3),
    (1, "Annual support plan", 5400, "Qualified", 25),
    (2, "CRM onboarding", 8000, "Won", 40),
    (3, "Mobile app MVP", 30000, "Contacted", 20),
    (4, "Data migration", 7500, "New", 1),
    (5, "Security audit", 9500, "Lost", 30),
    (6, "API integration", 15000, "Proposal", 16),
    (7, "Training workshop", 2500, "Qualified", 5),
    (8, "Analytics dashboard", 11000, "New", 2),
    (9, "Maintenance retainer", 3600, "Won", 12),
]

# (contact index, title, days from today; negative = overdue)
TASKS = [
    (0, "Send revised proposal", -2),
    (1, "Call to check renewal interest", -9),
    (3, "Book discovery meeting", 0),
    (6, "Follow up on proposal", -4),
    (7, "Send workshop agenda", 3),
    (8, "Share dashboard mockups", 7),
]

NOTES = [
    (0, "Prefers email over phone. Budget approved for Q1."),
    (3, "Wants a demo of the mobile prototype."),
]


def seed_if_empty() -> bool:
    """Insert demo data when there are no contacts yet. Returns True if it seeded."""
    db.init_db()
    with db.connect() as conn:
        if conn.execute("SELECT COUNT(*) FROM contacts").fetchone()[0] > 0:
            return False

    ids = []
    for name, email, company, phone in CONTACTS:
        ids.append(db.add_contact(name, email, company, phone)["id"])

    deal_ids = []
    for ci, title, value, stage, days_ago in DEALS:
        deal = db.create_deal(ids[ci], title, value, stage)
        deal_ids.append(deal["id"])
        # Back-date updated_at so some deals look "stale".
        stamp = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds")
        with db.connect() as conn:
            conn.execute("UPDATE deals SET updated_at = ? WHERE id = ?", (stamp, deal["id"]))

    for ci, title, offset in TASKS:
        db.add_task(ids[ci], title, (date.today() + timedelta(days=offset)).isoformat())

    for ci, text in NOTES:
        db.add_note(ids[ci], None, text)
    db.add_note(None, deal_ids[0], "Client asked for two design options.")
    return True
