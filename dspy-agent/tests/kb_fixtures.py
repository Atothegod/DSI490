"""Test-only KB rows. The approved rows here are fixtures; real KB statuses are untouched."""
import csv

FIELDS = ["kb_doc_id", "category", "title", "text", "source_org", "url", "status", "reviewed_by",
          "reviewed_at", "example_questions", "triggers", "hotline", "review_notes"]


def row(doc_id, number, *, status="approved", reviewer="ผู้ตรวจทดสอบ", date="2026-12-01",
        category="emergency", title=None):
    return {"kb_doc_id": doc_id, "category": category, "title": title or f"สายด่วน {number}",
            "text": f"โทร {number} ตลอด 24 ชั่วโมง", "source_org": "หน่วยงานทดสอบ", "url": "https://example.test",
            "status": status, "reviewed_by": reviewer, "reviewed_at": date, "example_questions": "",
            "triggers": "", "hotline": number, "review_notes": ""}


def kb_file(tmp_path, rows):
    path = tmp_path / "kb.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return path


APPROVED = [row("e1669", "1669"), row("e1784", "1784")]
