#!/usr/bin/env bash
# Create or reuse the kind cluster, install platform components, and validate readiness.
set -euo pipefail
source "$(dirname "$0")/common.sh"

require docker kind kubectl helm jq openssl curl
docker info > /dev/null
kind_version="$(kind version)"
[[ "$kind_version" == 'kind v0.33.0 '* ]] || { echo 'Use kind v0.33.0.' >&2; exit 1; }
clusters="$(kind get clusters)"
if ! grep -Fxq "$LAB_CLUSTER" <<< "$clusters"; then
    kind create cluster --name "$LAB_CLUSTER" --config "${SETUP_ROOT}/kind.yaml" \
        --kubeconfig "$KUBECONFIG" --wait 120s
else
    kind export kubeconfig --name "$LAB_CLUSTER" --kubeconfig "$KUBECONFIG"
fi

docker inspect "${LAB_CLUSTER}-control-plane" --format '{{json .HostConfig.PortBindings}}' |
    jq -e '."30920/tcp" == [{HostIp: "127.0.0.1", HostPort: "9200"}] and
        ."30561/tcp" == [{HostIp: "127.0.0.1", HostPort: "5601"}] and
        ."30090/tcp" == [{HostIp: "127.0.0.1", HostPort: "9090"}] and
        ."30903/tcp" == [{HostIp: "127.0.0.1", HostPort: "9093"}] and
        ."30020/tcp" == [{HostIp: "127.0.0.1", HostPort: "2020"}] and
        ."30080/tcp" == [{HostIp: "127.0.0.1", HostPort: "8080"}] and
        ."30100/tcp" == [{HostIp: "127.0.0.1", HostPort: "9100"}] and
        ."30496/tcp" == [{HostIp: "127.0.0.1", HostPort: "4096"}] and
        ."30443/tcp" == [{HostIp: "127.0.0.1", HostPort: "9443"}]' > /dev/null || {
        echo 'Cluster port mappings differ from kind.yaml. Recreate the lab to publish localhost endpoints.' >&2
        exit 1
    }

kubectl --context "$LAB_CONTEXT" get nodes -o json |
    jq -e '.items | length == 1 and .[0].status.nodeInfo.kubeletVersion == "v1.35.8"' > /dev/null || {
        echo 'Existing cluster differs from the pinned single-node layout. Recreate it explicitly.' >&2
        exit 1
    }
map_count="$(docker exec "${LAB_CLUSTER}-control-plane" cat /proc/sys/vm/max_map_count)"
if (( map_count < 262144 )); then
    echo 'vm.max_map_count must be at least 262144. See lab/README.md; no host settings were changed.' >&2
    exit 1
fi

kubectl --context "$LAB_CONTEXT" apply -f "${PLATFORM_ROOT}/components/00-namespaces/manifests.yaml"

helm upgrade --install monitoring kube-prometheus-stack \
    --repo https://prometheus-community.github.io/helm-charts --version 92.10.1 \
    --namespace monitoring --values "${PLATFORM_ROOT}/components/10-monitoring/values.yaml" --wait --timeout 10m

for secret in opensearch-admin opensearch-log-writer opensearch-log-reader opensearch-dashboards-server; do
    existing="$(kubectl --context "$LAB_CONTEXT" -n monitoring get secret "$secret" --ignore-not-found -o name)"
    if [[ -z "$existing" ]]; then
        openssl rand -hex 48 |
            jq -R --arg name "$secret" '{apiVersion: "v1", kind: "Secret",
                metadata: {name: $name, namespace: "monitoring"}, type: "Opaque",
                stringData: ({password: ("Lab1!" + .[0:48])} +
                    if $name == "opensearch-dashboards-server" then {cookie: .[48:96]} else {} end)}' |
            kubectl --context "$LAB_CONTEXT" create -f - > /dev/null
    fi
done

helm upgrade --install opensearch opensearch \
    --repo https://opensearch-project.github.io/helm-charts --version 3.9.0 \
    --namespace monitoring --values "${PLATFORM_ROOT}/components/20-opensearch/values.yaml" --wait --timeout 15m

kubectl --context "$LAB_CONTEXT" -n monitoring exec -i opensearch-0 -c opensearch -- bash -s \
    < "${PLATFORM_ROOT}/components/20-opensearch/configure.sh"

helm upgrade --install opensearch-dashboards opensearch-dashboards \
    --repo https://opensearch-project.github.io/helm-charts --version 3.9.0 \
    --namespace monitoring --values "${PLATFORM_ROOT}/components/25-opensearch-dashboards/values.yaml" --wait --timeout 15m

helm upgrade --install fluent-bit fluent-bit \
    --repo https://fluent.github.io/helm-charts --version 0.58.3 \
    --namespace monitoring --values "${PLATFORM_ROOT}/components/30-fluent-bit/values.yaml" --wait --timeout 10m

bash "${PLATFORM_ROOT}/application/install.sh"
bash "${SETUP_ROOT}/validate.sh"
