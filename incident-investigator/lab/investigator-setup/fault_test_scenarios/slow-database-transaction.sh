#!/usr/bin/env bash
# Hold product-row locks for a bounded interval, then release them and verify order recovery.
set +x
set -euo pipefail
source "$(dirname "$0")/../../platform/setup/common.sh"
require kubectl date
duration="${1:-900}"
[[ "$duration" =~ ^[0-9]+$ ]] && (( duration >= 30 && duration <= 3600 )) || {
    echo 'Usage: bash slow-database-transaction.sh [duration-seconds: 30..3600]' >&2
    exit 1
}
kc=(kubectl --context "$LAB_CONTEXT" -n application --request-timeout=20s)
application_name="inventory-maintenance-$(date +%s)-$$"
holder=""
database_started=false

sql() {
    "${kc[@]}" exec postgres-0 -- psql -X -U postgres -d inventory -v ON_ERROR_STOP=1 -Atqc "$1"
}

probe() {
    "${kc[@]}" exec deployment/traffic -- python3 -c '
import json, sys, time, urllib.error, urllib.request
request = urllib.request.Request("http://orders:8080/orders",
    data=b"{\"sku\":\"keyboard\",\"quantity\":1}", headers={"Content-Type": "application/json"})
started = time.monotonic()
try:
    response = urllib.request.urlopen(request, timeout=12)
except urllib.error.HTTPError as error:
    response = error
with response:
    body = json.load(response)
    print(json.dumps({"http_status": response.status, "result": body.get("status", body.get("error")),
                      "duration_seconds": round(time.monotonic() - started, 3)}))
    sys.exit(0 if response.status == int(sys.argv[1]) else 1)
' "$1"
}

cleanup() {
    status=$?
    trap - EXIT INT TERM HUP
    if [[ "$database_started" == true ]]; then
        # Target only this run's backend; disconnecting rolls its transaction back.
        sql "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name = '$application_name'" > /dev/null || exit 1
        if [[ -n "$holder" ]]; then wait "$holder" 2>/dev/null || true; fi
        echo "Locks released: $(date -u +%FT%TZ)"
        if ! probe 201; then
            sleep 3
            probe 201 || exit 1
        fi
        echo "Recovery verified: $(date -u +%FT%TZ)"
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

probe 201
[[ "$(sql "SHOW log_lock_waits")" == on ]] || { echo 'Enable PostgreSQL log_lock_waits first.' >&2; exit 1; }
echo "Lock transaction requested: $(date -u +%FT%TZ)"
database_started=true
# The server-side sleep bounds the fault even if the operator terminal is lost.
# FOR UPDATE locks every product row without modifying data. ROLLBACK releases all locks.
"${kc[@]}" --request-timeout=0 exec postgres-0 -- env "PGAPPNAME=$application_name" \
    psql -X -U postgres -d inventory -v ON_ERROR_STOP=1 -Atqc \
    "BEGIN; SET LOCAL statement_timeout = '$((duration + 30))s'; SELECT sku FROM products ORDER BY sku FOR UPDATE; SELECT pg_sleep($duration); ROLLBACK;" &
holder=$!

locked=false
for ((attempt = 0; attempt < 30; attempt++)); do
    if [[ "$(sql "SELECT count(*) FROM pg_stat_activity WHERE application_name = '$application_name' AND wait_event = 'PgSleep'")" == 1 ]]; then
        locked=true
        break
    fi
    kill -0 "$holder" 2>/dev/null || break
    sleep 1
done
[[ "$locked" == true ]] || { echo 'Could not confirm the blocking transaction.' >&2; exit 1; }
locked_at="$(date +%s)"
echo "Locks confirmed: $(date -u -d "@$locked_at" +%FT%TZ)"
echo "Automatic lock release expected by: $(date -u -d "@$((locked_at + duration))" +%FT%TZ)"
probe 502
echo "Order failures confirmed: $(date -u +%FT%TZ)"
wait "$holder"
holder=""
