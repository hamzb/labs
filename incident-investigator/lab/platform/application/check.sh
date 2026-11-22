#!/usr/bin/env bash
# Validate application readiness, end-to-end orders, Prometheus scraping, and indexed logs.
set -euo pipefail
APPLICATION_ROOT="$(cd "$(dirname "$0")" && pwd)"
source "${APPLICATION_ROOT}/../setup/common.sh"
require kubectl jq curl

for resource in statefulset/postgres deployment/inventory deployment/orders deployment/traffic; do
    kubectl --context "$LAB_CONTEXT" -n application rollout status "$resource" --timeout=180s
done
kubectl --context "$LAB_CONTEXT" -n application exec deployment/traffic -- python3 -c '
import urllib.request
request = urllib.request.Request("http://orders:8080/orders",
    data=b"{\"sku\":\"keyboard\",\"quantity\":1}", headers={"Content-Type": "application/json"})
with urllib.request.urlopen(request, timeout=15) as response:
    print(response.read(4096).decode())
' |
    jq -e '.status == "confirmed" and (.order_id | type == "string")' > /dev/null

for ((attempt = 0; attempt < 24; attempt++)); do
    metrics="$(curl --fail --silent --show-error --max-time 10 --get http://127.0.0.1:9090/api/v1/query \
        --data-urlencode 'query=count(up{namespace="application",job=~"orders|inventory|traffic"} == 1)')"
    logs="$(kubectl --context "$LAB_CONTEXT" -n monitoring exec -i opensearch-0 -c opensearch -- bash -c \
        'curl --silent --show-error --fail --insecure --max-time 15 \
        --user "lab_log_reader:$(cat /run/lab/log-reader/password)" \
        --header "Content-Type: application/json" \
        "https://localhost:9200/lab-logs-*/_search?allow_no_indices=true" --data-binary @-' <<'JSON'
{"size":0,"query":{"bool":{"filter":[{"range":{"@timestamp":{"gte":"now-5m"}}},{"match_phrase":{"kubernetes.namespace_name":"application"}}]}},"aggs":{"services":{"filters":{"filters":{"orders":{"match_phrase":{"event.service":"orders"}},"inventory":{"match_phrase":{"event.service":"inventory"}},"traffic":{"match_phrase":{"event.service":"traffic"}},"postgres":{"match_phrase":{"kubernetes.labels.app":"postgres"}}}}}}}
JSON
    )"
    if jq -e '.status == "success" and any(.data.result[]?; .value[1] == "3")' <<< "$metrics" > /dev/null &&
        jq -e '.aggregations.services.buckets | all(.[]; .doc_count > 0)' <<< "$logs" > /dev/null; then
        echo "Application ready: order confirmed, three metrics targets up, and all four workloads have indexed logs."
        exit 0
    fi
    sleep 5
done
echo 'Application telemetry is incomplete. Inspect Prometheus targets and Fluent Bit ingestion.' >&2
exit 1
