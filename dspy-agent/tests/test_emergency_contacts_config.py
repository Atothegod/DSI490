"""Blocker #2 (approved 2026-12-05): production refuses to start without
approved 1669 and 1784 emergency contacts, or with unreviewed KB documents enabled."""
import pytest
from fastapi.testclient import TestClient

from app.knowledge import KnowledgeBase, missing_emergency_contacts
from kb_fixtures import APPROVED, kb_file, row


# ---------------------------------------------------------------------------

def test_missing_emergency_contacts_reports_each_number(tmp_path):
    assert missing_emergency_contacts(KnowledgeBase(kb_file(tmp_path, APPROVED))) == []
    assert missing_emergency_contacts(KnowledgeBase(kb_file(tmp_path, [row("e1669", "1669")]))) == ["1784"]
    assert missing_emergency_contacts(KnowledgeBase(kb_file(tmp_path, []))) == ["1669", "1784"]


@pytest.mark.parametrize("rows", [
    [row("e1669", "1669"), row("e1784", "1784", status="mock_unreviewed")],
    [row("e1669", "1669"), row("e1784", "1784", date="")],
    [row("e1669", "1669"), row("e1784", "1784", category="safety")],
    # a row whose own text does not carry the number it claims is a misconfiguration
    [row("e1669", "1669"), {**row("e1784", "1784"), "title": "สายด่วน", "text": "โทรแจ้งเหตุ"}],
])
def test_unapproved_or_inconsistent_rows_do_not_count(tmp_path, rows):
    assert missing_emergency_contacts(KnowledgeBase(kb_file(tmp_path, rows))) == ["1784"]


def _start(monkeypatch, path, **env):
    from app import main
    for k, v in {"APP_ENV": "production", "LINE_CHANNEL_SECRET": "s", "LINE_USER_HMAC_SECRET": "h",
                 "LINE_CHANNEL_ACCESS_TOKEN": "t", "DATABASE_URL": "sqlite:///:memory:",
                 "KNOWLEDGE_PATH": str(path), **env}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("KB_ALLOW_UNREVIEWED", raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(main, "configure_dspy", lambda: "test")
    with TestClient(main.app) as client:
        return client.get("/health").status_code


def test_production_refuses_to_start_without_approved_1669_and_1784(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="1784"):
        _start(monkeypatch, kb_file(tmp_path, [row("e1669", "1669")]))


def test_production_refuses_unreviewed_kb_flag(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="KB_ALLOW_UNREVIEWED"):
        _start(monkeypatch, kb_file(tmp_path, APPROVED), KB_ALLOW_UNREVIEWED="1")


def test_production_refuses_the_shipped_mock_kb(monkeypatch):
    from app.main import APP_DIR
    with pytest.raises(RuntimeError, match="1669"):
        _start(monkeypatch, APP_DIR / "knowledge_th.csv")


def test_production_starts_with_approved_contacts(tmp_path, monkeypatch):
    assert _start(monkeypatch, kb_file(tmp_path, APPROVED)) == 200


def test_development_still_starts_without_approved_contacts(tmp_path, monkeypatch):
    assert _start(monkeypatch, kb_file(tmp_path, []), APP_ENV="development") == 200
