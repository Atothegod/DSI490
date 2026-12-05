# Live extraction check — Ruleset 1.2.0 (2026-12-05)

The messages are synthetic. The model was `gemini/gemini-3.1-flash-lite`.

| Run | Cases | Approved limit | Actual |
|---|---|---|---|
| Round 1 | 0–25, stopped at the cap after 16 | 30 calls | 30 calls, 0.0520 USD |
| Round 2 | 16–25 | 20 calls and 0.04 USD | 19 calls, 0.0335 USD |
| **Total** | **26** | **50 calls** | **49 calls, about 0.086 USD** |

- Raw results: `reports/live-ruleset-120-results.json` (round 1) and `reports/live-ruleset-120-results-round2.json` (round 2).
- Script: `dspy-agent/tests/live_ruleset_120_checks.py`. It has a hard call cap and a cost cap.
- Cost basis: USD 0.25 per 1M input tokens and USD 1.50 per 1M output tokens, Google's standard tier. Tokens used were 197,771 input and 24,055 output.

## Accuracy (scored under Ruleset 1.2.0, the ruleset that was live during the run)

Each measure has its own base:

| Measure | Definition | Result |
|---|---|---|
| **Extraction success rate** | The message got a valid extraction | **25/26 (96.2%)**. Case 1 failed with `LMTransportError`; the deterministic emergency fallback covers this case. |
| First-attempt parse rate | The default XML format parsed on the first call (round 2 only, which has the per-call log) | 1/10. The other 9 needed the JSON re-send; see `gemini-double-call-study.md`. |
| **Level accuracy** | C/H/M/L matches the expected level (P1 counts as medium) | **24/25 (96.0%)** |
| **Rule ID accuracy** | The exact rule matches | **23/25 (92.0%)** |
| **Unnecessary reassessment** | Expected a decided rule but got P1, so the bot asks again | **1/25 (4.0%)**: case 17 |
| False negative | The level is lower than expected | **0** |
| False positive | The level is higher than expected | **1**: case 17 (L1 → P1) |
| Required facts missing, or forbidden facts set | Fact-level check | 0 / 0 |

Ruleset 1.2.1 makes "ปลอดภัยดี" count as safe. The offline test `test_live_false_positive_case_is_now_l1` turns case 17 into L1. That test uses the quote "อยู่ชั้นสองปลอดภัยดี"; the live run did not store the quote Gemini actually gave. The next approved live check should confirm it.

### Mismatches

| # | Message | Expected | Actual | Level | Cause |
|---|---|---|---|---|---|
| 4 | น้ำเข้ามาเร็วมาก ไม่มีทางหนี กำลังจะจมน้ำ | C2 | C1 | correct (critical) | "จมน้ำ" anchors `life_threat`, so C1 matches first. Rule ID is wrong. |
| 17 | ไม่มีคนหมดสติ ทุกคนหายใจปกติ อยู่ชั้นสองปลอดภัยดี ไม่ต้องการความช่วยเหลือ | L1 | P1 | higher (safe direction) | Grounding removed the LLM's `in_safe_place=True` because the quote had no safe-place anchor. The case stays pending and the bot asks again. |

By category:

| Category | Level correct |
|---|---|
| Critical | 5/5, excluding the transport error |
| Multi-person | 4/4 |
| High | 8/8 |
| Negation | 3/4 (case 17 is the false positive) |
| Unknown | 5/5 |

## Why one message makes two calls

`calls_by_adapter` and `parse_failures` in round 2 were recorded per call:

- DSPy 3.5 first sends each request through `XMLAdapter`.
- For 9 of 10 messages, Gemini wrote unknown facts as the text `null` (or an empty string for `count_unclear`). Our `StrictBool | None` schema rejects that, so `AdapterParseError` is raised.
- DSPy then falls back to `JSONAdapter` and sends the whole request again. That second call is the one whose result we use.
- It is a format fallback. It is not a network retry (`num_retries=0`), and it is not work the extraction needs.
- The extraction would fail without it, so nothing was changed now, as the owner instructed.

Ways to reduce it to one call (each needs approval and a new live check before use):

- Pin `JSONAdapter`.
- Have the schema accept `"null"`/`""` as None before validation.

## Response time (extraction only, per message)

| Measure | Value |
|---|---|
| Mean | 4.05 s |
| Median | 4.19 s |
| Max | 5.19 s |
| Single-call case | about 2 s |

These times do not include the ResponseGenerator call or the database. LINE expects a webhook response within 2 s, which is why Blocker #4 (async webhook) matters.
