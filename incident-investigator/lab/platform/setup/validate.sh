#!/usr/bin/env bash
# Check deployed components, exposed endpoints, catalog JSON, and existing telemetry.
set -euo pipefail
source "$(dirname "$0")/common.sh"

require kubectl helm jq curl
kubectl --context "$LAB_CONTEXT" get namespace monitoring catalog application > /dev/null
kubectl --context "$LAB_CONTEXT" wait --for=condition=Ready node --all --timeout=120s

for release in monitoring opensearch opensearch-dashboards fluent-bit; do
    helm status "$release" --namespace monitoring --output json |
        jq -e '.info.status == "deployed"' > /dev/null || {
            echo "Helm release $release is missing or not deployed." >&2
            exit 1
        }
done

for resource in \
    deployment/monitoring-operator \
    deployment/monitoring-kube-state-metrics \
    statefulset/prometheus-monitoring-prometheus \
    statefulset/alertmanager-monitoring-alertmanager \
    statefulset/opensearch \
    deployment/opensearch-dashboards \
    daemonset/monitoring-prometheus-node-exporter \
    daemonset/fluent-bit; do
    kubectl --context "$LAB_CONTEXT" -n monitoring rollout status "$resource" --timeout=180s
done

kubectl --context "$LAB_CONTEXT" -n catalog rollout status deployment/catalog --timeout=180s
kubectl --context "$LAB_CONTEXT" -n catalog get service catalog -o json |
    jq -e '.spec.type == "NodePort" and any(.spec.ports[]; .nodePort == 30081)' > /dev/null
node_ip="$(kubectl --context "$LAB_CONTEXT" get nodes -o json |
    jq -er '[.items[0].status.addresses[] | select(.type == "InternalIP")][0].address')"
curl --silent --show-error --fail --connect-timeout 5 --max-time 15 \
    "http://${node_ip}:30081/catalog.json" | jq -e '.services | type == "array"' > /dev/null

kubectl --context "$LAB_CONTEXT" -n monitoring get service opensearch opensearch-dashboards \
    monitoring-prometheus monitoring-alertmanager fluent-bit monitoring-kube-state-metrics \
    monitoring-prometheus-node-exporter monitoring-operator -o json |
    jq -e 'all(.items[]; .spec.type == "NodePort" and
        any(.spec.ports[]; .nodePort == ({"9200":30920,"5601":30561,"9090":30090,
            "9093":30903,"2020":30020,"8080":30080,"9100":30100,"443":30443}[.port | tostring])))' > /dev/null
[[ "$(curl --silent --show-error --insecure --connect-timeout 5 --max-time 15 \
    --output /dev/null --write-out '%{http_code}' https://127.0.0.1:9200/)" == 401 ]] || {
    echo 'OpenSearch at https://localhost:9200 must return HTTP 401 without credentials.' >&2
    exit 1
}
[[ "$(curl --silent --show-error --connect-timeout 5 --max-time 15 \
    --output /dev/null --write-out '%{http_code}' http://127.0.0.1:5601/app/login)" == 200 ]] || {
    echo 'Dashboards login page is unavailable at http://localhost:5601.' >&2
    exit 1
}

for endpoint in \
    http://127.0.0.1:9090/-/ready \
    http://127.0.0.1:9093/-/ready \
    http://127.0.0.1:2020/api/v1/health \
    http://127.0.0.1:8080/metrics \
    http://127.0.0.1:9100/metrics \
    https://127.0.0.1:9443/metrics; do
    [[ "$(curl --silent --show-error --insecure --connect-timeout 5 --max-time 15 \
        --output /dev/null --write-out '%{http_code}' "$endpoint")" == 200 ]] || {
        echo "Localhost endpoint is unavailable: $endpoint" >&2
        exit 1
    }
done

for ((attempt = 0; attempt < 24; attempt++)); do
    metrics="$(kubectl --context "$LAB_CONTEXT" get --raw \
        '/api/v1/namespaces/monitoring/services/http:monitoring-prometheus:9090/proxy/api/v1/query?query=count%28kube_pod_info%7Bnamespace%3D%22monitoring%22%7D%29')"
    logs="$(kubectl --context "$LAB_CONTEXT" -n monitoring exec opensearch-0 -c opensearch -- bash -c \
        'curl --silent --show-error --fail --insecure --connect-timeout 5 --max-time 15 \
        --user "lab_log_reader:$(cat /run/lab/log-reader/password)" \
        "https://localhost:9200/lab-logs-*/_count?allow_no_indices=true"')"
    if jq -e '.status == "success" and any(.data.result[]?; (.value[1] | tonumber) > 0)' <<< "$metrics" > /dev/null &&
        jq -e '.count > 0' <<< "$logs" > /dev/null; then
        echo 'Lab ready: all components are deployed, metrics are scraped, and logs are indexed.'
        exit 0
    fi
    sleep 5
done

echo 'Telemetry is missing. Inspect Prometheus targets and Fluent Bit logs.' >&2
exit 1
