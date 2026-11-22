#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."

network="investigator-smoke-$$"
provider="${network}-provider"
investigator="${network}-agent"
cleanup() {
    status=$?
    if (( status != 0 )); then
        docker logs "$investigator" 2>&1 |
            sed -E 's/smoke-(model|password|log|kube)-canary/[redacted]/g' >&2 || true
    fi
    docker rm -f "$investigator" "$provider" > /dev/null 2>&1 || true
    docker network rm "$network" > /dev/null 2>&1 || true
    exit "$status"
}
trap cleanup EXIT

wait_healthy() {
    for ((attempt = 0; attempt < 60; attempt++)); do
        if [[ "$(docker inspect "$investigator" --format '{{.State.Health.Status}}')" == healthy ]]; then
            return
        fi
        [[ "$(docker inspect "$investigator" --format '{{.State.Running}}')" == true ]] || return 1
        sleep 1
    done
    return 1
}

docker build --build-arg "INVESTIGATOR_IMAGE=${INVESTIGATOR_IMAGE:-incident-investigator:local}" \
    -f tests/docker/Dockerfile -t incident-investigator:smoke .
docker network create "$network" > /dev/null
for profile in anthropic openai; do
    docker run -d --name "$provider" --network "$network" --network-alias provider \
        --init --read-only --no-healthcheck --cap-drop ALL --security-opt no-new-privileges \
        --entrypoint python3 incident-investigator:smoke /opt/smoke/provider.py > /dev/null
    if [[ "$profile" == anthropic ]]; then
        model_key=ANTHROPIC_API_KEY
    else
        model_key=OPENAI_API_KEY
    fi
    docker run -d --name "$investigator" --network "$network" --init --read-only \
        --cap-drop ALL --security-opt no-new-privileges \
        --tmpfs /home/investigator:uid=10001,gid=10001,mode=0700 \
        --tmpfs /workspace:uid=10001,gid=10001,mode=0700 --tmpfs /tmp:mode=1777 \
        --env "INVESTIGATOR_MODEL_PROFILE=$profile" --env "${model_key}=smoke-model-canary" \
        --env OPENCODE_PASSWORD=smoke-password-canary \
        --env PROMETHEUS_URL=http://provider:8080 --env OPENSEARCH_URL=http://provider:8080 \
        --env OPENSEARCH_LOG_READER_PASSWORD=smoke-log-canary --env OPENSEARCH_SSL_VERIFY=true \
        --env CATALOG_URL=http://provider:8080/catalog.json incident-investigator:smoke > /dev/null
    wait_healthy
    docker exec "$investigator" python3 /opt/smoke/verify.py
    if docker logs "$investigator" 2>&1 | grep -Eq 'smoke-(model|password|log|kube)-canary'; then
        echo 'Credential canary found in container logs' >&2
        exit 1
    fi
    docker stop "$provider" > /dev/null
    docker restart "$investigator" > /dev/null
    wait_healthy
    docker exec "$investigator" python3 /opt/investigator/scripts/agent.py health
    echo "$profile: starts and remains healthy with evidence sources offline"
    docker rm -f "$investigator" "$provider" > /dev/null
done
