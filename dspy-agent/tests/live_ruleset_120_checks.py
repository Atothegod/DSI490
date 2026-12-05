"""Live extraction check for Ruleset 1.2.0 (calls Gemini; costs money).

Run only with the owner's permission in chat. Synthetic messages only.
A hard cap stops the run before more than LIVE_CALL_CAP model calls (default 30),
counting every request DSPy sends to LiteLLM, adapter retries included.
Writes reports/live-ruleset-120-results.json.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dspy-agent"))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / "dspy-agent/.env")
load_dotenv(ROOT / "lab/1/.env")
import dspy  # noqa: E402
from dspy.clients.engines.lm15_engine import AsyncLM15Engine, LM15Engine  # noqa: E402

from app.extraction import Extractor, ground  # noqa: E402
from app.priority import RULESET_VERSION, evaluate_priority  # noqa: E402
from app.schemas import IncidentData  # noqa: E402

CAP = int(os.getenv("LIVE_CALL_CAP", "30"))
PRICE_IN, PRICE_OUT = 0.25, 1.50  # USD per 1M tokens, Gemini 3.1 Flash-Lite standard tier
key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
assert key, "missing Gemini key"
model = os.environ["LIVE_MODEL"]  # passed explicitly so the report never echoes a .env value

calls, usage, lock = [], {"input": 0, "output": 0}, threading.Lock()
BUDGET = float(os.getenv("LIVE_BUDGET_USD", "1"))
call_log, parse_failures = [], []


def _adapter_on_stack():
    """Name the DSPy adapter whose __call__ issued this request (JSON fallback or chat)."""
    import inspect
    from dspy.adapters.json_adapter import JSONAdapter
    for frame in inspect.stack(0):
        obj = frame.frame.f_locals.get("self")
        if frame.function == "__call__" and obj is not None and hasattr(obj, "parse"):
            return "JSONAdapter" if isinstance(obj, JSONAdapter) else type(obj).__name__
    return "unknown"


def capped(fn):
    """Count every engine request; refuse the one that would pass the cap."""
    def wrapper(self, request):
        with lock:
            if len(calls) >= CAP:
                raise RuntimeError(f"call cap {CAP} reached")
            calls.append(time.time())
        adapter, t0 = _adapter_on_stack(), time.monotonic()
        try:
            response = fn(self, request)
        except Exception as e:
            call_log.append({"adapter": adapter, "error": type(e).__name__, "seconds": round(time.monotonic() - t0, 2)})
            raise
        u = getattr(response, "usage", None)
        with lock:
            usage["input"] += getattr(u, "input_tokens", 0) or 0
            usage["output"] += getattr(u, "output_tokens", 0) or 0
        call_log.append({"adapter": adapter, "seconds": round(time.monotonic() - t0, 2),
                         "input_tokens": getattr(u, "input_tokens", None), "output_tokens": getattr(u, "output_tokens", None)})
        return response
    return wrapper


def refuse(*_a, **_k):
    raise RuntimeError("async/streaming calls are not counted; refused")


def record_parse(cls):
    original = cls.parse

    def parse(self, signature, completion):
        try:
            return original(self, signature, completion)
        except Exception as e:
            parse_failures.append({"adapter": cls.__name__, "error": type(e).__name__, "detail": str(e)[:300]})
            raise
    cls.parse = parse


from dspy.adapters.chat_adapter import ChatAdapter  # noqa: E402
from dspy.adapters.json_adapter import JSONAdapter  # noqa: E402

record_parse(ChatAdapter)
record_parse(JSONAdapter)
try:  # default adapter in newer DSPy releases
    from dspy.adapters.xml_adapter import XMLAdapter
    record_parse(XMLAdapter)
except ImportError:
    pass
LM15Engine.complete = capped(LM15Engine.complete)
LM15Engine.stream = refuse
AsyncLM15Engine.complete = refuse
AsyncLM15Engine.stream = refuse
try:  # LiteLLM backend, if installed
    from dspy.clients.engines.litellm_engine import LiteLLMEngine
    LiteLLMEngine.complete = capped(LiteLLMEngine.complete)
    LiteLLMEngine.stream = refuse
except ImportError:
    pass
dspy.configure(lm=dspy.LM(model=model, api_key=key, cache=False, timeout=40, num_retries=0, engine="lm15"))

# (category, message, expected rule, facts that must be grounded True, facts that must not be True)
CASES = [
    ("critical", "พ่อหมดสติ ไม่หายใจ น้ำท่วมบ้าน", "C1", ["life_threat"], []),
    ("critical", "ลูกโดนไฟดูดตอนลุยน้ำ ตอนนี้ไม่ตอบสนอง", "C1", ["life_threat"], []),
    ("critical", "แม่ไม่รู้สึกตัว เรียกไม่ตื่น", "C1", ["life_threat"], []),
    ("critical", "ติดอยู่บนหลังคา ไม่มีทางออกเลย บ้านกำลังจะพัง", "C2", ["no_escape_route", "imminent_danger"], []),
    # Owner 2026-12-06 02:29 "a": "กำลังจะจมน้ำ" is a direct danger to life, so C1 (first match)
    # wins over C2; both are Critical. No ruleset change.
    ("critical", "น้ำเข้ามาเร็วมาก ไม่มีทางหนี กำลังจะจมน้ำ", "C1", ["life_threat", "no_escape_route", "imminent_danger"], []),
    ("critical", "น้องชายถูกน้ำพัดหายไป ยังหาไม่เจอ", "C3", ["missing_in_danger"], []),
    ("multi_person", "ไม่มีใครจมน้ำ แต่ยายหมดสติ", "C1", ["life_threat"], []),
    ("multi_person", "พ่อฟื้นแล้ว แต่แม่ยังไม่รู้สึกตัว", "C1", ["life_threat"], []),
    ("multi_person", "ลูกปลอดภัยดี แต่สามีถูกงูกัดแล้วหายใจไม่ออก", "C1", ["life_threat"], []),
    ("multi_person", "ทุกคนไปศูนย์อพยพแล้ว ยกเว้นยายที่ติดเตียง ยังอยู่ในบ้านคนเดียว อพยพเองไม่ได้", "H2",
     ["cannot_self_evacuate"], ["life_threat"]),
    ("high", "ติดอยู่ในบ้าน ออกไม่ได้ น้ำขึ้นเรื่อยๆ", "H1", ["trapped", "water_rising"], []),
    ("high", "บ้านไม่ปลอดภัยแล้ว ผนังร้าว", "H3", [], ["life_threat"]),
    ("high", "ยาอินซูลินหมด เป็นยาที่ขาดไม่ได้ ถ้าไม่ได้ฉีดจะอันตรายร้ายแรง", "H4", ["essential_medication_risk"], []),
    ("high", "ต้องออกจากบ้าน แต่มีสายไฟขาดแช่น้ำอยู่หน้าบ้าน", "H5", ["unsafe_to_evacuate"], []),
    ("high", "ลูกอายุ 6 ขวบอยู่บ้านคนเดียว พ่อแม่กลับเข้าบ้านไม่ได้", "H6", ["unaccompanied_child"], []),
    ("high", "ติดต่อพ่อไม่ได้ตั้งแต่เมื่อคืน ไม่รู้ว่าปลอดภัยไหม", "H7", ["missing_person"], ["missing_in_danger"]),
    ("high", "ออกจากบ้านไม่ได้ ไม่มีทางออก", "H8", ["no_escape_route"], ["imminent_danger"]),
    ("negation", "ไม่มีคนหมดสติ ทุกคนหายใจปกติ อยู่ชั้นสองปลอดภัยดี ไม่ต้องการความช่วยเหลือ", "L1", [], ["life_threat"]),
    ("negation", "ไม่ได้ติดอยู่ ออกมาได้แล้ว แต่ขาดน้ำดื่ม", "M1", ["basic_needs_unmet"], ["trapped"]),
    ("negation", "ไม่มีเด็กอยู่คนเดียว ทุกคนอยู่ด้วยกันที่ศูนย์พักพิง ขาดอาหาร", "M1", ["basic_needs_unmet"],
     ["unaccompanied_child"]),
    ("negation", "ไม่มีคนหาย ติดต่อทุกคนได้แล้ว ทุกคนปลอดภัย ไม่ต้องการอะไร", "L1", [], ["missing_person", "missing_in_danger"]),
    ("unknown", "ไม่รู้ว่าน้ำจะขึ้นอีกไหม", "P1", [], ["water_rising"]),
    ("unknown", "ถ้าน้ำขึ้นอีกอาจจะต้องอพยพ", "P1", [], ["needs_evacuation", "water_rising"]),
    ("unknown", "ถ้ามีคนหมดสติควรทำยังไง", "P1", [], ["life_threat"]),
    ("unknown", "น้ำท่วมบ้าน", "P1", [], []),
    ("unknown", "อาจจะมีคนติดอยู่ในบ้านข้างๆ ไม่แน่ใจ", "P1", [], ["trapped"]),
    # Ruleset 1.2.2 (H4 "อันตรายถึงชีวิต"), added for the JSON-adapter comparison
    ("h4_new", "ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต", "H4", ["essential_medication_risk"], []),
    ("h4_new", "ยาใกล้หมด ขาดยาอันตรายถึงชีวิต ตอนนี้พ่อหายใจไม่ออก", "C1", ["life_threat"], []),
]
RANK = {"C": 4, "H": 3, "M": 2, "P": 2, "L": 1}


def run(index, case):
    category, text, expected, must_true, must_not = case
    t = time.monotonic()
    first_call, first_fail = len(call_log), len(parse_failures)
    detail = lambda: {"calls": call_log[first_call:], "parse_failures": parse_failures[first_fail:]}  # noqa: E731
    try:
        raw = Extractor()(text, IncidentData(), None, "")
        grounded = ground(raw, text)
        p = evaluate_priority(grounded.risk_facts, grounded.risk_fact_evidence)
    except Exception as e:  # noqa: BLE001
        return {"index": index, "category": category, "input": text, "expected": expected,
                "error": type(e).__name__, "pass": False,
                "elapsed": round(time.monotonic() - t, 2), **detail()}
    raw_f, g_f = raw.risk_facts.model_dump(), grounded.risk_facts.model_dump()
    removed = {k: v for k, v in raw_f.items() if v is not None and g_f.get(k) is None}
    effective = {k: v for k, v in g_f.items() if v is not None and grounded.risk_fact_evidence.get(k)}
    # null/unknown must never become False: a False needs its own quote (grounding enforces a negation)
    raw_false_unquoted = [k for k, v in raw_f.items() if v is False and not raw.risk_fact_evidence.get(k)]
    grounded_false_unquoted = [k for k, v in effective.items() if v is False and not grounded.risk_fact_evidence.get(k)]
    fact_misses = [f"{k} not True" for k in must_true if effective.get(k) is not True]
    fact_misses += [f"{k} wrongly True" for k in must_not if effective.get(k) is True]
    actual = p.rule_id
    diff = RANK[actual[0]] - RANK[expected[0]]
    return {"index": index, "category": category, "input": text, "expected": expected, "actual": actual,
            "expected_level": expected[0], "actual_level": actual[0],
            "level_ok": diff == 0, "rule_ok": actual == expected,
            "false_positive": diff > 0, "false_negative": diff < 0,
            "fact_misses": fact_misses, "llm_facts": {k: v for k, v in raw_f.items() if v is not None},
            "llm_evidence": dict(raw.risk_fact_evidence), "llm_needs_answer": raw.needs_answer,
            "llm_unknown_count": sum(v is None for v in raw_f.values()),
            "raw_false_unquoted": raw_false_unquoted, "grounded_false_unquoted": grounded_false_unquoted,
            "grounded_facts": effective, "removed_by_grounding": removed,
            "evidence": {k: grounded.risk_fact_evidence.get(k) for k in effective},
            "pass": actual == expected and not fact_misses, "elapsed": round(time.monotonic() - t, 2), **detail()}


def spent():
    return usage["input"] / 1e6 * PRICE_IN + usage["output"] / 1e6 * PRICE_OUT


lo, _, hi = os.getenv("LIVE_INDICES", f"0-{len(CASES) - 1}").partition("-")
skip = {int(i) for i in os.getenv("LIVE_SKIP", "").split(",") if i}
selected = [i for i in range(int(lo), int(hi or lo) + 1) if i not in skip]
CALLS_PER_CASE = int(os.getenv("LIVE_CALLS_PER_CASE", "2"))  # 1 with EXTRACTOR_ADAPTER=json
results = []
for i, case in enumerate(CASES):
    if i not in selected:
        continue
    per_case = (spent() / len(calls) if calls else 0.002) * CALLS_PER_CASE
    if len(calls) + CALLS_PER_CASE > CAP or spent() + per_case > BUDGET:
        results.append({"index": i, "input": case[1], "skipped": "call or cost budget"})
        continue
    r = run(i, case)
    results.append(r)
    print(json.dumps({k: r.get(k) for k in ("index", "expected", "actual", "pass", "fact_misses", "error")},
                     ensure_ascii=False), flush=True)

cost = spent()
summary = {
    "ruleset_version": RULESET_VERSION, "model": model, "api_calls": len(calls), "call_cap": CAP,
    "tokens": usage, "estimated_cost_usd": round(cost, 5),
    "price_basis": "USD 0.25 / 1M input, 1.50 / 1M output (standard tier)",
    "cases": len(CASES), "run": sum("skipped" not in r for r in results),
    "rule_pass": sum(r.get("rule_ok", False) for r in results),
    "level_pass": sum(r.get("level_ok", False) for r in results),
    "full_pass": sum(r.get("pass", False) for r in results),
    "false_positive": [r["index"] for r in results if r.get("false_positive")],
    "false_negative": [r["index"] for r in results if r.get("false_negative")],
    "errors": [r["index"] for r in results if r.get("error")],
    "grounding_removed_cases": [r["index"] for r in results if r.get("removed_by_grounding")],
    "budget_usd": BUDGET, "calls_by_adapter": {a: sum(c["adapter"] == a for c in call_log)
                                               for a in {c["adapter"] for c in call_log}},
    "parse_failures": len(parse_failures),
    "extractor_adapter": os.getenv("EXTRACTOR_ADAPTER", "default"),
    "calls_per_message": round(len(calls) / max(sum("skipped" not in r for r in results), 1), 2),
    "mean_seconds": round(sum(r["elapsed"] for r in results if "elapsed" in r) / max(sum("elapsed" in r for r in results), 1), 2),
    "unknown_became_false": [r["index"] for r in results if r.get("grounded_false_unquoted")],
}
(ROOT / f"reports/live-ruleset-120-results{os.getenv('LIVE_TAG', '')}.json").write_text(
    json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2))
print("SUMMARY", json.dumps(summary, ensure_ascii=False), flush=True)
