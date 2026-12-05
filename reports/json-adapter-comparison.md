# JSON Adapter: before and after (live check, 2026-12-05)

Approved limit: at most 26 calls and 0.045 USD, synthetic messages only. Model: `gemini/gemini-3.1-flash-lite`. Ruleset 1.2.2.

- After: `EXTRACTOR_ADAPTER=json`, raw results in `live-ruleset-120-results-json.json`.
- Before: DSPy's own format (XML first, JSON re-send on parse failure), rounds 1 and 2 in `live-ruleset-120-results.json` and `live-ruleset-120-results-round2.json`.
- Cases: the same 24 messages in both runs (indices 1–23 and 25; 0 and 24 were not re-run), plus the 2 new H4 cases (26, 27) in the JSON run only.

## Real cost of this run

| | Value |
|---|---|
| Calls | **26 / 26** |
| Tokens | 113,607 input, 10,881 output |
| Cost | **0.04472 USD / 0.045** (USD 0.25 per 1M input, 1.50 per 1M output) |
| Total live spend so far | 75 calls, about 0.130 USD (0.0520 + 0.0335 + 0.0447) |

## Comparison on the 24 shared cases

| Measure | Before (DSPy format) | After (JSON) |
|---|---|---|
| Calls per message | about 1.9 (9/10 needed a re-send) | **1.0** (26 JSONAdapter calls, 0 parse failures) |
| Extraction success | 23/24 (case 1 `LMTransportError`) | **24/24** |
| Level accuracy | 22/23 | **24/24** |
| Rule ID accuracy | 21/23 | **23/24** (case 4: C1 instead of C2, level correct) |
| False negatives | 0 | **0** |
| False positives | 1 (case 17, L1 → P1) | **0** (case 17 is now L1, confirming Ruleset 1.2.1) |
| Unnecessary reassessment | 1 | **0** |
| Mean extraction time | 3.97 s | **2.10 s** (−47%) |
| Median extraction time | 4.17 s | **2.09 s** |
| Max extraction time | 5.19 s | **2.81 s** |
| Input tokens per message | about 7,600 | **about 4,370** |

## New H4 cases

| # | Message | Expected | Actual |
|---|---|---|---|
| 26 | ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต | H4 | **H4** |
| 27 | ยาใกล้หมด ขาดยาอันตรายถึงชีวิต ตอนนี้พ่อหายใจไม่ออก | C1 | **C1** |

## Unknown and null

- JSON lets Gemini write `null`, which becomes `None` (unknown). That is the cause of the old double call.
- Each message left 6 to 14 facts unknown.
- Gemini sometimes wrote `false` with no quote (for example `in_safe_place`). Grounding removed every one, so **no unknown fact became False** (`unknown_became_false` is empty). The engine only lowers a level on quoted evidence.

## Decision

Every condition the owner set passed: one call per message, faster response, level accuracy not lower than before, no false negatives, unknown handled correctly, H4 correct. Per the instruction "หากผลผ่านให้ใช้ JSON Adapter ได้เลย", JSON is now the default in `dspy-agent/app/extraction.py`. `EXTRACTOR_ADAPTER=dspy` restores the old behavior.

Trade-off: with JSON forced there is no second format to fall back to. If Gemini returns malformed JSON, the extractor raises and the bot sends the deterministic emergency fallback (Blocker #3). This run had 0 such failures.
