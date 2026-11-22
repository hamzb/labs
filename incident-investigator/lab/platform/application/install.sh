#!/usr/bin/env bash
# Build and load the application image, preserve database credentials, and install the baseline.
set -euo pipefail
APPLICATION_ROOT="$(cd "$(dirname "$0")" && pwd)"
source "${APPLICATION_ROOT}/../setup/common.sh"
require docker kind kubectl jq openssl curl

docker build -t incident-investigator-application:local "$APPLICATION_ROOT"
kind load docker-image --name "$LAB_CLUSTER" incident-investigator-application:local
kubectl --context "$LAB_CONTEXT" apply -f "${PLATFORM_ROOT}/components/00-namespaces/manifests.yaml"
existing="$(kubectl --context "$LAB_CONTEXT" -n application get secret application-database --ignore-not-found -o name)"
if [[ -z "$existing" ]]; then
    openssl rand -hex 48 |
        jq -R '{apiVersion: "v1", kind: "Secret", metadata: {name: "application-database", namespace: "application"},
            type: "Opaque", stringData: {"admin-password": .[0:48], "inventory-password": .[48:96]}}' |
        kubectl --context "$LAB_CONTEXT" create -f - > /dev/null
fi
kubectl --context "$LAB_CONTEXT" apply -k "${APPLICATION_ROOT}/manifests"
kubectl --context "$LAB_CONTEXT" apply -f "${PLATFORM_ROOT}/components/35-catalog/manifests.yaml"
kubectl --context "$LAB_CONTEXT" apply -f "${PLATFORM_ROOT}/components/40-investigator-access/manifests.yaml"
kubectl --context "$LAB_CONTEXT" -n application rollout status statefulset/postgres --timeout=180s
# The local image tag is reused during development; restart deployments to pick up rebuilt code.
kubectl --context "$LAB_CONTEXT" -n application rollout restart deployment/orders deployment/inventory deployment/traffic
bash "${APPLICATION_ROOT}/check.sh"
