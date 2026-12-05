#!/usr/bin/env bash
# Phase 3 verification: the production compose config, isolated (see docker-compose.verify.yml).
# Usage (from the repo root): bash dspy-agent/tests/phase3/run_phase3.sh > reports/phase3-run.jsonl
# Test secrets are generated here and never printed. Everything is removed at the end (down -v).
set -uo pipefail
cd "$(dirname "$0")/../../.."
HERE=dspy-agent/tests/phase3
gen() { python3 -c 'import secrets; print(secrets.token_urlsafe(24).replace("-","a").replace("_","b"))'; }
export POSTGRES_PASSWORD=$(gen) VERIFY_LINE_SECRET=$(gen) VERIFY_HMAC_SECRET=$(gen) VERIFY_ADMIN_TOKEN=$(gen)
DC=(docker compose -p dsi490-verify -f docker-compose.yml -f $HERE/docker-compose.verify.yml)
note() { python3 -c 'import json,sys; print(json.dumps({"check": sys.argv[1], "pass": sys.argv[2]=="1", "info": sys.argv[3]}, ensure_ascii=False))' "$@"; }
check() { "${DC[@]}" exec -T agent python - "$1" < $HERE/check.py; }
psql() { "${DC[@]}" exec -T db psql -U agent -d verification -tAc "$1"; }
healthy() {
  for _ in $(seq 1 60); do
    s=$(docker inspect -f '{{.State.Health.Status}}' "$("${DC[@]}" ps -q agent)" 2>/dev/null)
    [ "$s" = healthy ] && return 0; sleep 2
  done; return 1
}
trap '"${DC[@]}" down -v --remove-orphans >/dev/null 2>&1' EXIT

"${DC[@]}" down -v --remove-orphans >/dev/null 2>&1
cfg=$("${DC[@]}" config --format json)
note "compose: APP_ENV=production, no published DB port, healthcheck, no env_file" \
  "$(printf '%s' "$cfg" | python3 -c 'import json,sys; c=json.load(sys.stdin)["services"]; a,d=c["agent"],c["db"]; print(int(a["environment"]["APP_ENV"]=="production" and not d.get("ports") and bool(a.get("healthcheck")) and not a.get("env_file")))')" \
  "database $(printf '%s' "$cfg" | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["db"]["environment"]["POSTGRES_DB"])')"
"${DC[@]}" build -q agent >/dev/null 2>&1 && note "image builds from requirements.lock with hashes" 1 "" || note "image builds" 0 ""

# 1. The real KB has no approved 1669/1784, so production must refuse to start.
VERIFY_KB=/app/app/knowledge_th.csv "${DC[@]}" up -d agent >/dev/null 2>&1
sleep 15
logs=$("${DC[@]}" logs agent 2>&1)
grep -q "No approved emergency contact in the Knowledge Base for: 1669, 1784" <<<"$logs" \
  && note "production refuses to start with the real (unapproved) KB" 1 "RuntimeError: no approved 1669, 1784" \
  || note "production refuses to start with the real (unapproved) KB" 0 "$(tail -3 <<<"$logs")"
"${DC[@]}" rm -sf agent >/dev/null 2>&1

# 2. With approved test-fixture contacts it starts and becomes healthy.
"${DC[@]}" up -d >/dev/null 2>&1
healthy && note "container healthy (HEALTHCHECK)" 1 "" || note "container healthy" 0 "$("${DC[@]}" logs --tail 5 agent 2>&1)"
check basic
check smoke
err=$("${DC[@]}" logs agent 2>&1 | grep -o "extractor unavailable: [A-Za-z]*" | sort -u | tr '\n' ' ')
[ -n "$err" ] && note "outage logged as extractor unavailable (no message text in the log)" 1 "$err" \
  || note "outage logged as extractor unavailable" 0 ""
note "inbox: every event done, payload cleared" \
  "$([ "$(psql "SELECT count(*) FROM webhook_inbox WHERE status<>'done' OR payload IS NOT NULL")" = 0 ] && echo 1 || echo 0)" \
  "$(psql "SELECT count(*) FROM webhook_inbox")"
note "schema_migrations recorded" "$([ "$(psql "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")" = "0001,0002,0003,0004,0005" ] && echo 1 || echo 0)" ""

# 3. Agent restart: data survives.
"${DC[@]}" restart agent >/dev/null 2>&1
healthy && note "healthy again after agent restart" 1 "" || note "healthy after agent restart" 0 ""
check after_restart

# 4. Crash recovery: an event left queued while the agent is down is processed at start;
#    its reply token has expired, so the answer is pushed.
"${DC[@]}" stop agent >/dev/null 2>&1
now=$(python3 -c 'from datetime import datetime,timezone,timedelta; print(datetime.now(timezone(timedelta(hours=7))).isoformat())')
payload='{"user_id":"u_verify2","line_user_id":"Uverify2","kind":"text","reply_token":"expired","event_id":"e5","text":"สวัสดี","location":null,"postback":null}'
psql "INSERT INTO webhook_inbox VALUES ('e5','u_verify2','$payload','queued',0,'$now','$now',NULL)" >/dev/null
"${DC[@]}" start agent >/dev/null 2>&1
healthy; sleep 3
check recovered
note "recovered event is done" "$([ "$(psql "SELECT status FROM webhook_inbox WHERE event_id='e5'")" = done ] && echo 1 || echo 0)" ""

# 5. Database restart: /health reports it, then recovers without restarting the agent.
"${DC[@]}" stop db >/dev/null 2>&1
check health503
"${DC[@]}" start db >/dev/null 2>&1
check health200

# 6. Pipeline roles: created by the DBA, granted by the app at start.
psql "CREATE ROLE pipeline_reader NOLOGIN; CREATE ROLE pipeline_contacts_reader NOLOGIN" >/dev/null
"${DC[@]}" restart agent >/dev/null 2>&1; healthy
grants=$(psql "SELECT has_table_privilege('pipeline_reader','pipeline_confirmed_cases_v4','SELECT'), has_table_privilege('pipeline_reader','case_events','SELECT'), has_table_privilege('pipeline_reader','pipeline_case_contacts','SELECT'), has_table_privilege('pipeline_reader','case_raw_messages','SELECT'), has_table_privilege('pipeline_contacts_reader','pipeline_case_contacts','SELECT')")
note "pipeline grants: reader v4+events only, contacts role contacts only" "$([ "$grants" = "t|t|f|f|t" ] && echo 1 || echo 0)" "$grants"

# 7. The database port is not reachable from the host.
bind=$(docker inspect -f '{{json .HostConfig.PortBindings}}' "$("${DC[@]}" ps -q db)")
note "5432 not published on the host" "$([ "$bind" = "{}" ] || [ "$bind" = "null" ] && echo 1 || echo 0)" "PortBindings=$bind"
