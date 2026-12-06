# Phase 3 verification (2026-12-05, re-run 2026-12-06 02:40)

Re-run on commit 5d4cdac after migration 0005: **30/30 pass**. The only script change: `schema_migrations recorded` now expects 0001-0005.

**Result: 30/30 Phase 3 checks pass. Go-live is blocked only by owner items: KB approval, the #14 option and production secrets. Production deploy is not approved.**

Branch `deploy-readiness`, nothing pushed. Raw results: `reports/phase3-run.jsonl`.

## How it was run

`bash dspy-agent/tests/phase3/run_phase3.sh` merges the real `docker-compose.yml` with `dspy-agent/tests/phase3/docker-compose.verify.yml`.

The override isolates the run from everything real:

| Concern | How it is isolated |
|---|---|
| Compose project | `dsi490-verify`, separate from the live project |
| Database | Named **`verification`**, in its own volume, removed at the end (`down -v`). The live volume was not touched. |
| Secrets | `env_file` reset, so no real secret was loaded. Test values are generated per run and never printed. |
| Gemini | An internal network with no internet, so Gemini cannot be reached. This *is* the Gemini outage test. No calls, no cost. |
| LINE | Calls go to a local mock (`line_mock.py`) through `LINE_API_BASE`. No call reaches LINE. |
| KB | Starts with test-fixture contacts approved for 1669/1784. The real KB is used only to check that production refuses to start. |

## Results

### Configuration

| Check | Result |
|---|---|
| Merged compose: `APP_ENV=production`, healthcheck, DB port not published, DB named `verification` | ✅ |
| Image builds from `requirements.lock` with `--require-hashes` | ✅ |
| Production refuses to start with the real KB, where 1669/1784 are unapproved | ✅ `RuntimeError` |
| Container becomes healthy (Docker HEALTHCHECK → `/health`) | ✅ |
| Runs as non-root | ✅ uid 10001 |
| 5432 not published on the host | ✅ `PortBindings={}` |
| `schema_migrations` = 0001, 0002, 0003 | ✅ |

### Endpoints in production

| Check | Result |
|---|---|
| `/health` | ✅ 200 `database: ok` |
| `/docs`, `/redoc`, `/openapi.json`, `/dev/chat` | ✅ 404 |
| `/dev/database`, even with the admin token | ✅ 404 |
| `/chat` without a token | ✅ 403 |

### Webhook smoke test with a test signature

| Check | Result |
|---|---|
| Bad signature | ✅ 403 |
| Ack time | ✅ 0.006 s (LINE needs under 2 s) |
| First message, before consent | ✅ Privacy notice plus approved 1669/1784 (High #6) |
| Consent postback | ✅ replied |
| Duplicate delivery of the same event | ✅ not processed again |
| Inbox after delivery | ✅ every event `done`, message text cleared |

### Gemini outage (real network failure, not a stub)

| Check | Result |
|---|---|
| "แม่หมดสติ น้ำท่วมบ้าน" | ✅ ack 0.006 s, then the deterministic fallback with 1669 and 1784 |
| Log | ✅ `extractor unavailable: LMTransportError`, with no message text |

### Restarts

| Check | Result |
|---|---|
| Agent restart | ✅ healthy again; consent kept, so no second privacy notice |
| Agent down while an event waits in the inbox | ✅ processed at start. Its expired reply token got 400, so it fell back to a push. Status `done`. |
| Database stopped | ✅ `/health` → 503 |
| Database started again | ✅ 200 without restarting the agent |

### Pipeline roles

✅ `pipeline_reader` can read v4 and `case_events`, but not contacts or raw messages. `pipeline_contacts_reader` can read contacts only.

### Unit, integration and UI tests

| Suite | Result |
|---|---|
| `pgtest.sh` against the disposable `verification` Postgres | **445 passed**, 0 failed, 0 skipped (re-run after the one-process and outage-replay changes) |
| `web_checks.cjs` | PASS |

## Not covered by this run

- **Real Gemini answers.** The happy path was checked by the approved live runs earlier the same day: JSON adapter, 26 calls, level 24/24, no false negatives. See `json-adapter-comparison.md`.
- **Real LINE delivery, Flex rendering on a phone, and the HTTPS endpoint.** These need the production channel.
- **Replay after an outage end to end.** The run has no internet, so Gemini never comes back. Replay is covered by `test_outage_replay.py`.
- **Load.** There was no concurrent-user load test. Per-user ordering and parallelism are covered by unit tests only.

## Go-live checklist

Owner items:

- [ ] Approve KB `emergency_1669_how_to_call` and `emergency_1784_flood_report` (`kb-emergency-contacts-review.md`). They now hold only facts from the official sites.
- [ ] Choose option A, B or C for showing unconfirmed critical cases (#14). Claude then builds it as an additive v5 view and re-runs this check.
- [ ] PDPA (#13) is on hold until a project owner is named. Decide whether go-live may happen before that.
- [ ] Give the go for production deploy. **Not given yet.**

Setup on the production host:

- [ ] Fill the production `.env`:
  - `POSTGRES_PASSWORD`, letters and digits only. An existing volume keeps the password it was created with.
  - `LINE_CHANNEL_SECRET`
  - `LINE_CHANNEL_ACCESS_TOKEN`
  - `LINE_USER_HMAC_SECRET`, kept stable
  - `AGENT_ADMIN_TOKEN`
  - `GEMINI_API_KEY`
- [ ] Do not set `LINE_API_BASE` or `KB_ALLOW_UNREVIEWED`.
- [ ] Have the DBA run `dspy-agent/migrations/pipeline_roles.sql`.
- [ ] Put HTTPS in front of port 8010 and set the LINE webhook URL to `/line/webhook`. Turn on redelivery in the LINE console.
- [ ] Back up the Postgres volume before the first deploy. Rollback means redeploying the previous image; the schema only adds, so the old code still runs.

After deploy:

- [ ] Check `/health`.
- [ ] Send one real test message from a staff LINE account.
- [ ] Watch the logs for `extractor unavailable`.
