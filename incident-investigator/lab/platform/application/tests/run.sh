#!/usr/bin/env bash
# Run transactional integration tests on an isolated Docker network and remove all fixtures.
set +x
set -euo pipefail
APPLICATION_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fixture="order-processing-test-$$"
cleanup() {
    status=$?
    docker rm -fv "${fixture}-orders" "${fixture}-inventory" "${fixture}-postgres" > /dev/null 2>&1 || true
    docker network rm "$fixture" > /dev/null 2>&1 || true
    exit "$status"
}
trap cleanup EXIT
docker build -t incident-investigator-application:local "$APPLICATION_ROOT"
docker network create "$fixture" > /dev/null
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
export INVENTORY_DB_PASSWORD="$(openssl rand -hex 24)"
postgres_image="$(awk '$1 == "image:" && $2 ~ /^postgres:/ { print $2 }' "${APPLICATION_ROOT}/manifests/postgres.yaml")"
docker run -d --name "${fixture}-postgres" --network "$fixture" --network-alias postgres \
    --env POSTGRES_PASSWORD --env INVENTORY_DB_PASSWORD --env POSTGRES_DB=inventory \
    --mount "type=bind,src=${APPLICATION_ROOT}/manifests/01-schema.sql,dst=/docker-entrypoint-initdb.d/01-schema.sql,readonly" \
    "$postgres_image" > /dev/null
ready=false
for ((attempt = 0; attempt < 60; attempt++)); do
    if docker exec "${fixture}-postgres" pg_isready -U postgres -d inventory > /dev/null 2>&1; then
        ready=true
        break
    fi
    sleep 1
done
[[ "$ready" == true ]] || { echo 'Disposable PostgreSQL did not become ready.' >&2; exit 1; }
export DB_PASSWORD="$INVENTORY_DB_PASSWORD"
docker run -d --name "${fixture}-inventory" --network "$fixture" --network-alias inventory \
    --read-only --cap-drop ALL --security-opt no-new-privileges \
    --env SERVICE_NAME=inventory --env DB_USER=inventory --env DB_PASSWORD \
    incident-investigator-application:local > /dev/null
docker run -d --name "${fixture}-orders" --network "$fixture" --network-alias orders \
    --read-only --cap-drop ALL --security-opt no-new-privileges \
    --env SERVICE_NAME=orders incident-investigator-application:local > /dev/null
for service in inventory orders; do
    ready=false
    for ((attempt = 0; attempt < 30; attempt++)); do
        if docker exec "${fixture}-${service}" python3 -c \
            'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8080/readyz", timeout=2)' > /dev/null 2>&1; then
            ready=true
            break
        fi
        sleep 1
    done
    [[ "$ready" == true ]] || { echo "$service did not become ready." >&2; exit 1; }
done
export TEST_DB_PASSWORD="$POSTGRES_PASSWORD"
docker run --rm --network "$fixture" --read-only --cap-drop ALL --security-opt no-new-privileges \
    --env TEST_DB_PASSWORD --entrypoint python3 \
    --mount "type=bind,src=${APPLICATION_ROOT}/tests/test_application.py,dst=/tests.py,readonly" \
    incident-investigator-application:local /tests.py -v
