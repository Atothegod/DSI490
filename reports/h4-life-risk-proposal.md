# Proposal: H4 should recognize "อันตรายถึงชีวิต" (approved and implemented as Ruleset 1.2.2)

Status: **approved by the owner on 2026-12-05 and implemented as Ruleset 1.2.2.** The test file was renamed to `tests/test_h4_life_risk.py` and the xfail markers were removed. It adds tests for symptoms already happening (C1), several problems in one message, and negation.

## Problem

The message "ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต" comes out as **P1** (pending) instead of **H4** (high). A person who needs life-sustaining medicine is therefore not prioritized.

## Root cause

`essential_medication_risk` is set True only if the quote matches its anchor in `_ANCHORS`, in `dspy-agent/app/priority.py`. The anchor requires a medicine or device word together with one of these phrases:

`ขาดไม่ได้ | อันตรายร้ายแรง | จำเป็นต่อชีวิต | เสียชีวิต`

"อันตรายถึงชีวิต", "อันตรายต่อชีวิต", "ถึงแก่ชีวิต" and "ถึงตาย" are not in that list. Grounding therefore drops a correct LLM proposal, and the case falls through to P1.

- This is a vocabulary gap only.
- The conditional "ถ้า" is already allowed for this fact (`priority.py`, the check that skips `ถ้า|หาก` for `essential_medication_risk`), so no hedge logic is involved.
- Evidence: the `PROPOSED_H4` cases in `tests/test_h4_life_risk_proposal.py` give P1 today.

## Proposed change (two regexes)

| Place | Add |
|---|---|
| `_ANCHORS["essential_medication_risk"]`, after a medicine or device word | `อันตราย(?:ถึง\|ต่อ)ชีวิต \| ถึงแก่ชีวิต \| ถึงตาย` |
| Same anchor, phrase before the medicine or device word | `อันตราย(?:ถึง\|ต่อ)ชีวิต` |
| `_FALSE_REPORTS["essential_medication_risk"]` (negation) | `ไม่(?:ได้\|มี)?อันตราย(?:ถึง\|ต่อ)ชีวิต \| ไม่ถึง(?:ตาย\|แก่ชีวิต)` |

The rule table, the levels and Contract v4 stay the same. Only grounding vocabulary changes.

## Examples

| Message | Today | Proposed |
|---|---|---|
| ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต | P1 | **H4** |
| ขาดยาความดัน อันตรายต่อชีวิต | P1 | **H4** |
| เครื่องช่วยหายใจไม่มีไฟ ถ้าดับนานอาจถึงตาย | P1 | **H4** |
| ออกซิเจนจะหมดคืนนี้ ถึงแก่ชีวิตได้ | P1 | **H4** |
| ยาหมด ไม่อันตรายถึงชีวิต | P1 | P1 (negation) |
| ขาดยาแก้แพ้ ไม่มีอันตรายต่อชีวิต | P1 | P1 (negation) |
| ถ้ายาหมดจะอันตรายถึงชีวิตไหม | P1 | P1 (question) |
| ยาหมด ถ้าไม่ได้ยาจะอันตรายร้ายแรง | H4 | H4 (unchanged) |

## Regression test

`dspy-agent/tests/test_h4_life_risk_proposal.py` covers three groups:

- **The four proposed H4 cases.** They are `xfail(strict=True)` today. Once the change is applied they pass, and strict mode then forces the marker to be removed.
- **Existing anchors.** These must stay H4.
- **Negated or asked life risk.** These must not become H4.

## Prototype check (applied temporarily, then reverted)

| Check | Result |
|---|---|
| The 4 proposed cases | all became H4 |
| The 7 guard cases | all passed |
| The rest of the suite | 334 passed, 0 failed (Postgres tests skipped in that run) |
| The exhaustive rule-table test | not affected, because the change is to grounding only |

## Risk

- **Over-triage risk:** "ถึงตาย" could appear in a hyperbolic complaint, for example "ยาหมด เบื่อจะถึงตาย". That message would then become H4, which is an error toward higher urgency.
- **Mitigation:** the anchor still needs a medicine or device word within 60 characters.
