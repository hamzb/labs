#!/usr/bin/env bash
# Set shared lab paths, Kubernetes context, and Helm state; provide prerequisite checks.
set -euo pipefail

SETUP_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLATFORM_ROOT="$(cd "${SETUP_ROOT}/.." && pwd)"
LAB_ROOT="$(cd "${PLATFORM_ROOT}/.." && pwd)"
LAB_CLUSTER=investigation-lab
if [[ -f "${SETUP_ROOT}/.env" ]]; then
    source "${SETUP_ROOT}/.env"
fi
LAB_CONTEXT="kind-${LAB_CLUSTER}"
export LC_ALL=C
export PATH="${LAB_ROOT}/.state/bin:$PATH"
export KIND_EXPERIMENTAL_PROVIDER=docker
export KUBECONFIG="${LAB_ROOT}/.state/kubeconfig"
# Existing-cluster commands may use an operator kubeconfig from a separate checkout.
if [[ "${1:-}" == "--operator-access" && -n "${LAB_ADMIN_KUBECONFIG:-}" ]]; then
    export KUBECONFIG="$LAB_ADMIN_KUBECONFIG"
fi
export HELM_KUBECONTEXT="$LAB_CONTEXT"
export HELM_CACHE_HOME="${LAB_ROOT}/.state/helm-cache"
export HELM_CONFIG_HOME="${LAB_ROOT}/.state/helm-config"
export HELM_DATA_HOME="${LAB_ROOT}/.state/helm-data"
umask 077
mkdir -p "${LAB_ROOT}/.state"

require() {
    local tool
    for tool in "$@"; do
        command -v "$tool" > /dev/null || { echo "Install $tool and add it to PATH." >&2; exit 1; }
    done
}
