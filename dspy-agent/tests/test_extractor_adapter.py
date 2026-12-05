"""Item 4 (study, 2026-12-05): why one extraction makes two Gemini calls, and the
opt-in EXTRACTOR_ADAPTER=json setting. Offline only; no real model is called.
The production default is unchanged until a live check is approved."""
import json

import dspy
import pytest
from dspy.adapters.chat_adapter import FieldInfoWithName
from dspy.adapters.json_adapter import JSONAdapter
from dspy.adapters.xml_adapter import XMLAdapter
from dspy.utils import DummyLM
from dspy.utils.exceptions import AdapterParseError

from app.extraction import ExtractIncident, Extractor
from app.schemas import Extraction, IncidentData, RiskFacts

EX = Extraction(risk_facts=RiskFacts(life_threat=True), risk_fact_evidence={"life_threat": "แม่หมดสติ"})
FIELD = {FieldInfoWithName("result", ExtractIncident.output_fields["result"]): EX}
XML_OWN = XMLAdapter().format_field_with_value(FIELD)
# What Gemini wrote in the live run: unknown facts as the text "null", not as an empty element.
XML_GEMINI = XML_OWN.replace("<water_rising />", "<water_rising>null</water_rising>")
JSON_GEMINI = json.dumps({"result": {**EX.model_dump(mode="json"), "count_unclear": False}}, ensure_ascii=False)


class ScriptedLM(DummyLM):
    """Returns raw completions in order, whatever the adapter asked for."""

    def __init__(self, completions):
        super().__init__([{}] * len(completions))
        self.completions = iter(completions)

    def _format_answer_fields(self, _fields):
        return next(self.completions)


def test_root_cause_xml_rejects_null_text_but_json_accepts_null():
    assert XMLAdapter().parse(ExtractIncident, XML_OWN)["result"].risk_facts.life_threat is True
    with pytest.raises(AdapterParseError):
        XMLAdapter().parse(ExtractIncident, XML_GEMINI)
    assert JSONAdapter().parse(ExtractIncident, JSON_GEMINI)["result"].risk_facts.water_rising is None


def run(monkeypatch, setting, completions):
    if setting is None:
        monkeypatch.delenv("EXTRACTOR_ADAPTER", raising=False)
    else:
        monkeypatch.setenv("EXTRACTOR_ADAPTER", setting)
    lm = ScriptedLM(completions)
    with dspy.context(lm=lm, adapter=None):
        result = Extractor()("แม่หมดสติ", IncidentData(), None, "")
    return result, len(lm.history)


def test_default_adapter_makes_two_calls_when_gemini_writes_null(monkeypatch):
    result, calls = run(monkeypatch, None, [XML_GEMINI, JSON_GEMINI])
    assert calls == 2 and result.risk_facts.life_threat is True


def test_opt_in_json_adapter_makes_one_call(monkeypatch):
    result, calls = run(monkeypatch, "json", [JSON_GEMINI])
    assert calls == 1 and result.risk_facts.life_threat is True and result.risk_facts.water_rising is None


def test_unknown_setting_is_refused(monkeypatch):
    monkeypatch.setenv("EXTRACTOR_ADAPTER", "yaml")
    with pytest.raises(ValueError):
        Extractor()
