#!/usr/bin/env bash
# Temporarily constrain Inventory memory, confirm OOM failures, then restore the original resources/strategy.
set +x
set -euo pipefail
source "$(dirname "$0")/../../platform/setup/common.sh"
require kubectl jq date
fault_duration="${1:-900}"
[[ "$fault_duration" =~ ^[0-9]+$ ]] && (( fault_duration >= 60 && fault_duration <= 3600 )) || {
    echo 'Usage: bash low-inventory-memory.sh [duration-seconds: 60..3600]' >&2
    exit 1
}
kc=(kubectl --context "$LAB_CONTEXT" -n application --request-timeout=20s)
snapshot="$(mktemp "${LAB_ROOT}/.state/inventory-resources.XXXXXX.json")"
"${kc[@]}" get deployment inventory -o json | jq '{spec: {strategy: .spec.strategy,
    template: {spec: {containers: [.spec.template.spec.containers[] | select(.name == "inventory") | {name, resources}]}}}}' > "$snapshot"
jq -e '.spec.template.spec.containers | length == 1' "$snapshot" > /dev/null
changed=false

probe() {
    "${kc[@]}" exec deployment/traffic -- python3 -c '
import json, sys, time, urllib.error, urllib.request
request=urllib.request.Request("http://orders:8080/orders",data=b"{\"sku\":\"keyboard\",\"quantity\":1}",headers={"Content-Type":"application/json"})
started=time.monotonic()
try:
    response=urllib.request.urlopen(request,timeout=12)
except urllib.error.HTTPError as error:
    response=error
with response:
    result=json.load(response)
    print(json.dumps({"http_status":response.status,"result":result.get("status",result.get("error")),"duration_seconds":round(time.monotonic()-started,3)}))
    sys.exit(0 if response.status in [int(value) for value in sys.argv[1].split(",")] else 1)
' "$1"
}

restore() {
    status=$?
    trap - EXIT INT TERM HUP
    if [[ "$changed" == true ]]; then
        echo "Recovery starting: $(date -u +%FT%TZ)"
        "${kc[@]}" patch deployment inventory --type=strategic --patch-file "$snapshot" || exit 1
        "${kc[@]}" --request-timeout=0 rollout status deployment/inventory --timeout=180s || exit 1
        probe 201 || exit 1
        echo "Recovery verified: $(date -u +%FT%TZ)"
    fi
    rm -f "$snapshot"
    exit "$status"
}
trap restore EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

probe 201
changed=true
started="$(date +%s)"
echo "Memory fault requested: $(date -u -d "@$started" +%FT%TZ)"
echo "Automatic recovery scheduled: $(date -u -d "@$((started + fault_duration))" +%FT%TZ)"
# Recreate ensures an old healthy replica does not hide the failing replacement.
"${kc[@]}" patch deployment inventory --type=strategic --patch \
    '{"spec":{"strategy":{"type":"Recreate","rollingUpdate":null},"template":{"spec":{"containers":[{"name":"inventory","resources":{"requests":{"memory":"8Mi"},"limits":{"memory":"16Mi"}}}]}}}}'
confirmed=false
for ((attempt = 0; attempt < 90; attempt++)); do
    if "${kc[@]}" get pods -l app=inventory -o json | jq -e 'any(.items[];
        any(.spec.containers[]; .name == "inventory" and .resources.limits.memory == "16Mi") and
        any(.status.containerStatuses[]?; .name == "inventory" and
            (.lastState.terminated.reason == "OOMKilled" or .state.terminated.reason == "OOMKilled")))' > /dev/null; then
        confirmed=true
        break
    fi
    sleep 2
 done
[[ "$confirmed" == true ]] || { echo 'OOMKilled was not confirmed; restoring the baseline.' >&2; exit 1; }
echo "OOMKilled confirmed: $(date -u +%FT%TZ)"
probe 502,504
echo "Order failures confirmed: $(date -u +%FT%TZ)"
remaining=$((started + fault_duration - $(date +%s)))
if (( remaining > 0 )); then sleep "$remaining"; fi
