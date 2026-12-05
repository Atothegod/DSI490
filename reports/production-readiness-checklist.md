# Production Readiness Checklist: Agent 1 Flood Intake (2026-12-05)

Branch: `deploy-readiness`. Nothing has been pushed or deployed. **The owner has not approved go-live.**

Legend:
- ✅ done, with evidence
- 🟡 done in code, but waiting on a person
- ⛔ open

## Evidence of this round (2026-12-05)

| Check | Result |
|---|---|
| Full test suite against the disposable `verification` Postgres | **421 passed, 0 failed, 0 skipped** (`pgtest.sh`) |
| Web UI checks | `web_checks.cjs` PASS: JS syntax, 8 postback actions, location button, busy guard |
| Docker image build | `requirements.lock` installs with `--require-hashes` |
| Container user | uid 10001; the code is read-only to it |
| Container `/health` | development config with SQLite in memory: `{"status":"ok","database":"ok"}` |
| Container with `APP_ENV` unset | Refuses to start without the LINE secrets, so it runs as production |
| pip-audit on `requirements.lock` | Only diskcache PYSEC-2026-2447 (no fixed release). Mitigated: the DSPy disk cache is off. |
| Live Gemini (synthetic messages only) | 75 calls in total, about 0.130 USD. The JSON-adapter run was 26 calls and 0.0447 USD. |

## Blockers

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Under-triage from hedge words | ✅ | Ruleset 1.1.2 → 1.2.2; `test_life_threat_grounding.py`, `test_ruleset_120.py` |
| 2 | Approved KB 1669/1784; production refuses to start without them | 🟡 | Code ✅ (`0933dfe`). Both docs are still `mock_unreviewed` and now cite niems.go.th and disaster.go.th (`8ec1f7f`). **The owner must approve them.** See `kb-emergency-contacts-review.md`. |
| 3 | Deterministic emergency fallback when Gemini fails | ✅ | `10afb58`, `6454b3b`; `test_emergency_fallback.py` |
| 4 | Async webhook: 2 s ack, durable inbox, at most once per event, per-user order | ✅ | `2cf2aed`; `test_async_webhook.py` |
| 5 | DB pool, reconnect, `/health` checks the DB | ✅ | `d333828`, `00ce972`; `test_db_resilience.py` |

## Highs

| # | Item | Impact | Priority | Status |
|---|---|---|---|---|
| 6 | Emergency numbers before consent | First message "แม่หมดสติ" got only the privacy notice | 1 | ✅ `636dfe6`, `test_pre_consent_emergency.py` |
| 7 | `/dev/database`, `/docs`, `/openapi.json` open in production | A leaked admin token would expose all personal data | 2 | ✅ `8af480d`, 404 in production |
| 8 | `APP_ENV` not fail-closed | A typo would open `/chat` without auth | 2 | ✅ Only `development` is non-production; compose sets `production` |
| 9 | Hard-coded DB password, 5432 published | A guessable password and an exposed DB | 2 | ✅ `POSTGRES_PASSWORD` required; no published port; `docker-compose.dev.yml` |
| 10 | Unpinned dependencies; diskcache advisory | A rebuild could change parsing silently, as happened with the DSPy adapter | 3 | ✅ Pinned with a hashed lock; disk cache off |
| 11 | Root container, no HEALTHCHECK | Root inside the container on a compromise; no restart on a hang | 3 | ✅ `8af480d`, `469ceaf`; verified by building the image |
| 12 | No migrations; manual GRANT | A new version might not start, or the Pipeline could not read | 3 | ✅ `fa4582a`. The DBA runs `migrations/pipeline_roles.sql` once. |
| 13 | PDPA retention, notice | Not PDPA compliant | 2 | ⛔ Proposal only (`high-13-14-proposals.md`). Needs N days, the data controller and a contact. |
| 14 | Unconfirmed critical cases invisible to the back office | A critical case can be missed | 1 | ⛔ Proposal only: v5 view, options A/B/C. Owner's decision. |
| 15 | Work not committed | — | — | ✅ All committed on `deploy-readiness` |

## Priority engine

- Ruleset **1.2.2**. Contract v4 `{level, reason}` and the 4 levels are unchanged.
- Changes since 1.1.1: 1.1.2 (hedges per clause), 1.2.0 (approved rule set), 1.2.1 ("ปลอดภัยดี"), 1.2.2 (H4 "อันตรายถึงชีวิต").
- Extractor: JSON adapter is the default (`9b9304b`), with 1 call per message.
- Live results on the shared set:

| Measure | Result |
|---|---|
| Level accuracy | 24/24 |
| Rule ID accuracy | 23/24 (case 4 gives C1 instead of C2, at the same level) |
| False negatives | 0 |
| False positives | 0 |
| Mean extraction time | 2.10 s |

## Before go-live (people)

- [ ] Approve KB `emergency_1669_how_to_call` and `emergency_1784_flood_report`. Confirm the 24-hour, free and LINE ID claims and the call steps, which are still from secondary sources.
- [ ] Decide #13: retention N, data controller, contact; then the notice text.
- [ ] Decide #14: option A, B or C.
- [ ] DBA: create `pipeline_reader` and `pipeline_contacts_reader` (`migrations/pipeline_roles.sql`).
- [ ] Set the secrets in the production `.env`:
  - `POSTGRES_PASSWORD`
  - `LINE_CHANNEL_SECRET`
  - `LINE_CHANNEL_ACCESS_TOKEN`
  - `LINE_USER_HMAC_SECRET`
  - `AGENT_ADMIN_TOKEN`
  - `GEMINI_API_KEY`

  Never commit them.
- [ ] An existing Postgres volume keeps the password it was created with (`agentpass` locally). Set `POSTGRES_PASSWORD` to that value, or rotate it with `ALTER USER`.
- [ ] Decide on Gemini's data policy for messages sent abroad (audit #21).

## Phase 3 verification (not run yet; needs the owner's go)

- [ ] `docker compose up` with the production config against a DB named `verification`, never the live volume.
- [ ] `/health`, a signed webhook smoke test, a restart test, a mocked Gemini outage.
- [ ] Write `reports/verification-latest.md` with the go-live sign-off.

## Medium and Low still open (not blocking, from the Phase 1 audit)

- #16 the confirm step is not atomic
- #17 v4 COALESCE to medium (fix only as v5)
- #18 reminder scan and indexes
- #19 structured logs and metrics
- #20 rate limit and body size
- #21 name detection
- #22 P1 stored as medium internally
- #25 `ชัก` matching `ชักช้า` (a rule change; needs approval)
- #26 runbook, backup and rollback
