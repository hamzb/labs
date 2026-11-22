#!/usr/bin/env bash
# Export host access endpoints and login credentials to the gitignored lab/.env file.
set +x
set -euo pipefail
source "$(dirname "$0")/common.sh"
require docker kubectl jq

[[ -f "$KUBECONFIG" ]] || { echo 'Create the lab before exporting its environment.' >&2; exit 1; }
temporary="$(mktemp "${LAB_ROOT}/.state/env.XXXXXX")"
trap 'rm -f "$temporary"' EXIT

bindings="$(docker inspect "${LAB_CLUSTER}-control-plane" --format '{{json .HostConfig.PortBindings}}')"
services="$(kubectl --context "$LAB_CONTEXT" -n monitoring get service -o json)"
endpoints="$(jq -nr --argjson bindings "$bindings" --argjson services "$services" '
    $services.items[] as $service |
    $service.spec.ports[] | select(.nodePort != null) |
    . as $port | ($bindings["\(.nodePort)/tcp"] // [])[] |
    select(.HostIp == "127.0.0.1") |
    ($service.metadata.name | sub("^monitoring-"; "") |
        if . == "operator" then "prometheus-operator" else . end |
        ascii_upcase | gsub("-"; "_")) as $name |
    (if $service.metadata.name == "opensearch" or $port.name == "https"
        then "https" else "http" end) as $scheme |
    "\($name)_URL=" + ("\($scheme)://localhost:\(.HostPort)" | @sh)')"
[[ -n "$endpoints" ]] || { echo 'No localhost component endpoints found.' >&2; exit 1; }
printf '%s\n' "$endpoints" > "$temporary"
node_ip="$(kubectl --context "$LAB_CONTEXT" get nodes -o json |
    jq -er '[.items[0].status.addresses[] | select(.type == "InternalIP")][0].address')"
catalog_port="$(kubectl --context "$LAB_CONTEXT" -n catalog get service catalog -o json |
    jq -er '.spec.ports[] | select(.name == "http") | .nodePort')"
printf 'CATALOG_URL=%s\n' "$(jq -nr --arg url "http://${node_ip}:${catalog_port}/catalog.json" '$url | @sh')" >> "$temporary"
printf 'KUBECONFIG=%s\n' "$(jq -nr --arg path "$KUBECONFIG" '$path | @sh')" >> "$temporary"
printf 'KUBE_CONTEXT=%s\n' "$(jq -nr --arg context "$LAB_CONTEXT" '$context | @sh')" >> "$temporary"
api_url="$(kubectl --context "$LAB_CONTEXT" config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
[[ -n "$api_url" ]] || { echo 'Kubernetes API endpoint is missing from kubeconfig.' >&2; exit 1; }
printf 'KUBERNETES_API_URL=%s\n' "$(jq -nr --arg url "$api_url" '$url | @sh')" >> "$temporary"

printf 'OPENSEARCH_ADMIN_USERNAME=admin\n' >> "$temporary"
kubectl --context "$LAB_CONTEXT" -n monitoring get secret opensearch-admin -o json |
    jq -er '.data.password | select(type == "string" and length > 0) | @base64d |
        select(length > 0) | "OPENSEARCH_ADMIN_PASSWORD=" + (. | @sh)' >> "$temporary"

if [[ -f "${LAB_ROOT}/investigator/.env" ]]; then
    jq -nr --rawfile runtime "${LAB_ROOT}/investigator/.env" '
        [$runtime | split("\n")[] |
            capture("^(?<key>OPENCODE_PASSWORD|OPENCODE_SERVER_PASSWORD)=(?<value>.*)$")] | from_entries as $settings |
        "OPENCODE_SERVER_URL=http://127.0.0.1:4096",
        (if ($settings.OPENCODE_PASSWORD // $settings.OPENCODE_SERVER_PASSWORD) then
            "OPENCODE_PASSWORD=" + ($settings.OPENCODE_PASSWORD // $settings.OPENCODE_SERVER_PASSWORD | @sh) else empty end)' >> "$temporary"
fi
if [[ -f "${LAB_ROOT}/.env" ]]; then
    sed -n 's/^export //; /^KUBERNETES_TOKEN_EXPIRES_AT=/p' "${LAB_ROOT}/.env" >> "$temporary"
fi

sed -i 's/^/export /' "$temporary"
chmod 600 "$temporary"
mv -f "$temporary" "${LAB_ROOT}/.env"
echo "Exported host access settings to ${LAB_ROOT}/.env (mode 600)."
