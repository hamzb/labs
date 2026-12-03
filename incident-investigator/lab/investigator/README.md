# Run the incident response agent in kind

Run these commands from the project root after `make -C lab/platform up`. The client runs on the workstation. OpenCode and the three MCP servers run together in a single pod in the `application` namespace.

## Prepare and deploy

On first use, create a private settings file and fill in the selected provider key:

```bash
install -m 600 lab/investigator/.env.example lab/investigator/.env
```

The example selects OpenAI. For Anthropic, select the Anthropic profile, use its API key, and remove or change the OpenAI model overrides. To use settings from a different private checkout, export `INVESTIGATOR_ENV_FILE` with its absolute path. Preparation reads the file without changing it and imports only supported model settings, the selected provider key and the optional OpenCode password. If this cluster was provisioned from another checkout, set `LAB_ADMIN_KUBECONFIG` to its administrator kubeconfig for the three commands below. Add its `lab/.state/bin` to `PATH` if that is where the lab tools are installed. The kubeconfig is used by host-side setup only.

```bash
make -C lab/platform investigator
make -C lab/platform investigator-check
make -C lab/platform env
```

The deployment target installs the read-only RBAC, copies the OpenSearch reader password from the monitoring namespace into the agent’s runtime Secret, builds the image, loads it into kind, and rolls out the Deployment. An omitted OpenCode password is generated on first deployment and reused on later runs. Rerun the target after changing the image or credentials. Readiness checks the authenticated OpenCode API. The separate check also reports the selected model and the three MCP connection statuses without making a model request.

## Access and storage

| Integration | Pod connection |
| --- | --- |
| Prometheus | `http://monitoring-prometheus.monitoring.svc:9090` |
| OpenSearch | `https://opensearch.monitoring.svc:9200` using the log-reader identity; demo TLS verification is disabled |
| Application catalog | `http://catalog.catalog.svc:8080/catalog.json` |
| Kubernetes | In-cluster API endpoint, projected service account token and cluster CA |

The pod opts in to token projection for `application/investigator`. Kubernetes rotates the token; no kubeconfig, host API endpoint, or manual token renewal is needed. The service account has read access to selected resources and cannot read Secrets, exec into pods or mutate workloads. Shell commands share the agent’s access to mounted credentials. The pod can reach other cluster Services under the cluster’s network policy; tool restrictions are not network isolation.

The Deployment runs as UID/GID 10001, with a read-only root filesystem and dropped capabilities. It keeps OpenCode data and the workspace in separate directories on the `investigator-state` PVC. A single replica and the Recreate strategy allow one writer. Pod replacement preserves the claim; deleting the claim or the kind cluster deletes its data. This deployment starts with its own state.

## Connect from the workstation

In one terminal:

```bash
source lab/.env
kubectl --context "$KUBE_CONTEXT" -n application port-forward deployment/investigator 4096:4096
```

In another:

```bash
source lab/.env
opencode --server "$OPENCODE_SERVER_URL"
```

Use the matching OpenCode 2.3.0 client. The server binds to loopback inside the pod. If port 4096 is already in use on the workstation, forward `14096:4096` and connect to `http://127.0.0.1:14096`. The forwarding process ends when the selected pod is replaced; start it again to reconnect.

Follow the [fault scenarios](fault_test_scenarios/README.md) to investigate with the agent. Store private exports and transcripts under the gitignored `fault_test_results/` directory.
