#!/usr/bin/env bash
# Build the image, load it into kind, and deploy a single investigator with persistent state.
set -euo pipefail
source "$(dirname "$0")/../platform/setup/common.sh" --operator-access
require docker kind kubectl python3
setup_dir="${LAB_ROOT}/investigator-setup"
manifest_dir="${LAB_ROOT}/investigator"
runtime_secret="${manifest_dir}/runtime-secret.json"
runtime_env="${INVESTIGATOR_ENV_FILE:-${setup_dir}/.env}"
[[ -r "$runtime_env" ]] || { echo 'Create lab/investigator-setup/.env from its .env.example and set the provider API key.' >&2; exit 1; }
python3 "${setup_dir}/prepare-access.py" --context "$LAB_CONTEXT" --env-file "$runtime_env" --output "$runtime_secret"
docker build -t incident-investigator:pod "${LAB_ROOT}/../build"
kind load docker-image incident-investigator:pod --name "$LAB_CLUSTER"
# Use server-side apply so Kubernetes does not copy credentials into a last-applied annotation.
if ! kubectl --context "$LAB_CONTEXT" apply --server-side --field-manager=investigator-setup \
    -f "$runtime_secret" > /dev/null 2>&1; then
    echo "Could not apply the investigator runtime Secret." >&2
    exit 1
fi
kubectl --context "$LAB_CONTEXT" apply \
    -f "${manifest_dir}/rbac.yaml" -f "${manifest_dir}/storage.yaml" \
    -f "${manifest_dir}/deployment.yaml" -f "${manifest_dir}/service.yaml"
# Reused tag and Secret names require new pods to pick up their current contents.
kubectl --context "$LAB_CONTEXT" -n application rollout restart deployment/investigator
kubectl --context "$LAB_CONTEXT" -n application rollout status deployment/investigator --timeout=240s
