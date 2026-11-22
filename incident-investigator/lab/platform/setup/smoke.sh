#!/usr/bin/env bash
# Create temporary resources to verify fresh log, metric, and alert delivery, then clean them up.
set -euo pipefail
source "$(dirname "$0")/common.sh"
require kubectl jq

name="lab-smoke-$(date +%s)-$$"
pod_created=false
rule_created=false
cleanup() {
    if "$rule_created"; then
        kubectl --context "$LAB_CONTEXT" -n application delete prometheusrule "$name" --ignore-not-found > /dev/null
    fi
    if "$pod_created"; then
        kubectl --context "$LAB_CONTEXT" -n application delete pod "$name" --ignore-not-found --wait=false > /dev/null
    fi
}
trap cleanup EXIT

kubectl --context "$LAB_CONTEXT" create -f - <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: ${name}
  namespace: application
spec:
  restartPolicy: Never
  automountServiceAccountToken: false
  containers:
    - name: logger
      image: busybox:1.37.0
      command: [sh, -c]
      args:
        - 'while true; do echo "{\"message\":\"${name}\",\"service\":\"lab-smoke\"}"; sleep 5; done'
      resources:
        requests:
          cpu: 10m
          memory: 8Mi
        limits:
          memory: 32Mi
YAML
pod_created=true

kubectl --context "$LAB_CONTEXT" create -f - <<YAML
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: ${name}
  namespace: application
  labels:
    release: monitoring
spec:
  groups:
    - name: ${name}
      rules:
        - alert: LabSmokeTest
          expr: vector(1)
          labels:
            severity: info
            namespace: application
            validation_run: ${name}
          annotations:
            summary: Synthetic lab validation alert; not a real incident.
YAML
rule_created=true
kubectl --context "$LAB_CONTEXT" -n application wait --for=condition=Ready "pod/$name" --timeout=120s
query="$(jq -rn --arg query "kube_pod_info{namespace=\"application\",pod=\"$name\"}" '$query | @uri')"

for ((attempt = 0; attempt < 36; attempt++)); do
    metrics="$(kubectl --context "$LAB_CONTEXT" get --raw \
        "/api/v1/namespaces/monitoring/services/http:monitoring-prometheus:9090/proxy/api/v1/query?query=$query")"
    logs="$(kubectl --context "$LAB_CONTEXT" -n monitoring exec -i opensearch-0 -c opensearch -- bash -s -- "$name" <<'BASH'
set -euo pipefail
curl --silent --show-error --fail --insecure --connect-timeout 5 --max-time 15 \
    --user "lab_log_reader:$(cat /run/lab/log-reader/password)" \
    --get 'https://localhost:9200/lab-logs-*/_search' \
    --data-urlencode "q=log:\"$1\"" --data-urlencode size=1
BASH
    )"
    alerts="$(kubectl --context "$LAB_CONTEXT" get --raw \
        /api/v1/namespaces/monitoring/services/http:monitoring-alertmanager:9093/proxy/api/v2/alerts)"
    if jq -e '.status == "success" and any(.data.result[]?; (.value[1] | tonumber) == 1)' <<< "$metrics" > /dev/null &&
        jq -e --arg name "$name" 'any(.hits.hits[]?; ._source.event.message == $name and ._source.kubernetes.namespace_name == "application")' <<< "$logs" > /dev/null &&
        jq -e --arg name "$name" 'any(.[]; .labels.validation_run == $name and .status.state == "active")' <<< "$alerts" > /dev/null; then
        echo 'Smoke test passed: fresh application log, Kubernetes pod metric, and firing Alertmanager alert.'
        exit 0
    fi
    sleep 5
done

echo 'Smoke test failed: fresh logs, metrics, or alert delivery is missing.' >&2
exit 1
