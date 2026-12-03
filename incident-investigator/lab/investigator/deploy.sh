#!/usr/bin/env bash
# Build the image, load it into kind, and deploy a single investigator with persistent state.
set -euo pipefail
source "$(dirname "$0")/../platform/setup/common.sh" --operator-access
require docker kind kubectl python3
agent_dir="${LAB_ROOT}/investigator"
runtime_env="${INVESTIGATOR_ENV_FILE:-${agent_dir}/.env}"
[[ -r "$runtime_env" ]] || { echo "Create the investigator .env from .env.example and set the provider API key." >&2; exit 1; }
kubectl --context "$LAB_CONTEXT" apply -f "${PLATFORM_ROOT}/components/40-investigator-access/manifests.yaml"
python3 "${agent_dir}/prepare-access.py" --context "$LAB_CONTEXT" --env-file "$runtime_env"
docker build -t incident-investigator:pod "${LAB_ROOT}/../build"
kind load docker-image incident-investigator:pod --name "$LAB_CLUSTER"
kubectl --context "$LAB_CONTEXT" apply -f "${agent_dir}/deployment.yaml"
# Reused tag and Secret names require new pods to pick up their current contents.
kubectl --context "$LAB_CONTEXT" -n application rollout restart deployment/investigator
kubectl --context "$LAB_CONTEXT" -n application rollout status deployment/investigator --timeout=240s
