# Study: why one extraction makes two Gemini calls (offline, 2026-12-05)

Status: **resolved.** The owner approved a live check (26 calls, 0.045 USD). It passed, so `EXTRACTOR_ADAPTER=json` is now the default and `EXTRACTOR_ADAPTER=dspy` restores the old format. Results: `json-adapter-comparison.md`.

## Evidence (round 2 live check, per-call log in `reports/live-ruleset-120-results-round2.json`)

| | Calls | Input tokens | Output tokens | Mean time |
|---|---|---|---|---|
| XMLAdapter (first try) | 10 | 39,213 | 5,561 | 2.01 s |
| JSONAdapter (fallback) | 9 | 39,163 | 3,710 | 2.11 s |

- 9 of 10 messages failed to parse with `AdapterParseError`. In every one, pydantic rejected the string `'null'` for a `StrictBool | None` field (or `''` for `count_unclear`).
- In all 9 cases, the result that grounding and the rule engine used came from the **JSON call**.

## Root cause

| Step | What happens |
|---|---|
| 1 | DSPy 3.5 uses `XMLAdapter` by default (`dspy/adapters/utils.py`, `_get_adapter`). Older DSPy versions used ChatAdapter; `dspy-ai` is not pinned (audit #10). |
| 2 | In XML, a field with value None must be an empty element `<water_rising />`. Gemini writes `<water_rising>null</water_rising>`, so the parse fails. |
| 3 | `ChatAdapter.__call__` catches `AdapterParseError` and re-sends **the whole request** through `JSONAdapter`. |

So this is a format fallback. It is not a network retry (`num_retries=0`) and it is not work the extraction needs. Reproduced offline in `dspy-agent/tests/test_extractor_adapter.py`:

- the XML parse fails on `null`
- JSON accepts `null`
- default mode makes 2 calls, and JSON mode makes 1

## Option 1 (recommended first): use JSONAdapter for the Extractor only

- **Code (added, opt-in):** `EXTRACTOR_ADAPTER=json` makes the Extractor call `dspy.context(adapter=JSONAdapter())`. The ResponseGenerator is unchanged. Any other value refuses to start.
- **Accuracy impact:** it should be the same as today. In 9/10 live messages the result we used already came from JSONAdapter. The prompt was the same as forcing it, because the fallback builds the request again from scratch.
  - In the 1/10 message where XML parsed, JSON mode would produce a different completion. Only a live check can confirm that.
  - With JSON forced there is no further fallback. If Gemini returned malformed JSON, the extractor would raise and the bot would send the deterministic emergency fallback (Blocker #3). Today the XML→JSON path gives a second chance in that case.
- **Cost and time saved:** about 49% fewer input tokens and about 1 fewer call per message. Extraction time per message drops from about 4.1 s to about 2.1 s.

## Option 2 (not recommended now): make the schema accept `"null"` text

A pre-validator could treat `"null"` and `""` as None so that XML parses. This changes how every model output is read, and it hides format drift. Option 1 is smaller.

## Needed before switching production (awaiting approval)

1. A live check with `EXTRACTOR_ADAPTER=json` on the same 26 synthetic cases: about **26 calls, about 0.045 USD** (one JSON call is about 0.0017 USD). Compare these against round 1+2:
   - extraction success
   - level accuracy
   - rule ID accuracy
   - false negatives
   - latency
2. Pin `dspy-ai` (audit #10). The default adapter changed between versions, which is how this double call appeared.
