"""Owner 2026-12-06 01:55 in the HTML chat: "น้ำท่วมบ้าน ตาติดเตียง 1 คน ขอเรืออพยพ" asked
"how many people?" without noticing the elderly grandfather. A grandparent given with a count
is proposed as elderly and confirmed with the user, who is also asked about anyone else."""
from app.agent import Agent1
from app.extraction import elderly_in_incident
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file


def test_one_grandparent_with_a_count_is_proposed():
    assert elderly_in_incident("น้ำท่วมบ้าน ตาติดเตียง 1 คน ขอเรืออพยพ") == {"elderly": 1}


def test_mixed_with_group_counts_proposes_everyone():
    text = "น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ"
    assert elderly_in_incident(text) == {"other": 2, "children": 1, "elderly": 1}


def test_hypothesis_is_not_proposed():
    assert elderly_in_incident("ถ้ายายติดเตียง 1 คน จะทำยังไง") is None


def test_the_bot_confirms_the_elderly_grandfather(tmp_path):
    def model(text, *args):
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          risk_facts={"needs_evacuation": True}, risk_fact_evidence={"needs_evacuation": "ขอเรืออพยพ"},
                          help_status="known", help_evidence="ขอเรืออพยพ", context_complete=True)
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=model, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    out = a.handle("u", text="น้ำท่วมบ้าน ตาติดเตียง 1 คน ขอเรืออพยพ")
    assert out.pending_question == "affected_people_confirmation"
    assert "ผู้สูงอายุ 1 คน" in out.output_text and "มีใครเพิ่มเติม" in out.output_text
