#!/usr/bin/env bash
# Temporarily misconfigure Orders' Inventory URL, then restore it automatically.
set +x
set -euo pipefail
source "$(dirname "$0")/../../platform/setup/common.sh"
require kubectl date
duration="${1:-900}"
[[ "$duration" =~ ^[0-9]+$ ]] && (( duration >= 60 && duration <= 3600 )) || {
    echo 'Usage: bash wrong-inventory-endpoint.sh [duration-seconds: 60..3600]' >&2
    exit 1
}
kc=(kubectl --context "$LAB_CONTEXT" -n application --request-timeout=20s)
original="$("${kc[@]}" get deployment orders -o jsonpath='{.spec.template.spec.containers[?(@.name=="orders")].env[?(@.name=="INVENTORY_URL")].value}')"
[[ -n "$original" ]] || { echo 'Orders must have an explicit INVENTORY_URL.' >&2; exit 1; }
fault_url=http://inventory-unavailable.invalid:8080
[[ "$original" != "$fault_url" ]] || { echo 'This fault is already active.' >&2; exit 1; }
changed=false

probe() {
    "${kc[@]}" exec deployment/traffic -- python3 -c '
import json, sys, urllib.error, urllib.request
request = urllib.request.Request("http://orders:8080/orders",
    data=b"{\"sku\":\"keyboard\",\"quantity\":1}", headers={"Content-Type": "application/json"})
try:
    response = urllib.request.urlopen(request, timeout=12)
except urllib.error.HTTPError as error:
    response = error
with response:
    body = json.load(response)
    print(json.dumps({"http_status": response.status, "result": body.get("status", body.get("error"))}))
    sys.exit(0 if response.status == int(sys.argv[1]) else 1)
' "$1"
}

restore() {
    status=$?
    trap - EXIT INT TERM HUP
    if [[ "$changed" == true ]]; then
        echo "Recovery starting: $(date -u +%FT%TZ)"
        current="$("${kc[@]}" get deployment orders -o jsonpath='{.spec.template.spec.containers[?(@.name=="orders")].env[?(@.name=="INVENTORY_URL")].value}')" || exit 1
        if [[ "$current" == "$fault_url" ]]; then
            "${kc[@]}" set env deployment/orders "INVENTORY_URL=$original" || exit 1
        elif [[ "$current" != "$original" ]]; then
            echo 'Orders configuration was changed externally; refusing to overwrite it.' >&2
            exit 1
        fi
        "${kc[@]}" rollout status deployment/orders --timeout=180s || exit 1
        probe 201 || exit 1
        echo "Recovery verified: $(date -u +%FT%TZ)"
    fi
    exit "$status"
}
trap restore EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

probe 201
# Set the flag before the API call so interruption during a successful update still restores it.
changed=true
"${kc[@]}" set env deployment/orders "INVENTORY_URL=$fault_url"
"${kc[@]}" rollout status deployment/orders --timeout=180s
probe 502
started="$(date +%s)"
echo "Fault confirmed: $(date -u -d "@$started" +%FT%TZ)"
echo "Automatic recovery scheduled: $(date -u -d "@$((started + duration))" +%FT%TZ)"
sleep "$duration"
