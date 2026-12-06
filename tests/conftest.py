import pytest

from crm_mcp import db


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    """Every test gets its own empty SQLite file, so tests never affect each other."""
    monkeypatch.setenv("CRM_DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("CRM_SEED", "0")
    db.init_db()
