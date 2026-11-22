# Investigator Tools

The image contains a fixed toolset. OpenCode starts each MCP server directly over stdio through native V2 `mcp.servers` entries; no wrapper or setup/check script participates. Each entry sets `codemode: false` to retain direct tool exposure and explicit startup, catalog, and execution timeouts.

| System | Packaged server | Native configuration |
| --- | --- | --- |
| Prometheus | [prometheus/prometheus-mcp](https://github.com/prometheus/prometheus-mcp), v0.18.0 | Read-only query/discovery flags in OpenCode's command |
| OpenSearch | [opensearch-project/opensearch-mcp-server-py](https://github.com/opensearch-project/opensearch-mcp-server-py), v0.12.0 | Single-cluster mode, environment references, `config/opensearch.yaml` |
| Kubernetes | [containers/kubernetes-mcp-server](https://github.com/containers/kubernetes-mcp-server/tree/v0.1.2), v0.1.2 | `config/kubernetes.toml`, runtime `KUBECONFIG` |
| Application catalog | curl and jq | ConfigMap-backed HTTP JSON service at `CATALOG_URL` |

The Dockerfile explicitly installs the two checksum-verified binaries and Python requirements. Alpine's `gcompat` supports the published Kubernetes binary; scientific Python dependencies required by OpenSearch come from Alpine packages. The Python MCP SDK is pinned to 2.3.0. Other transitive dependencies are resolved during the build.

Alertmanager remains installed in the lab but is not an investigator MCP integration. Prometheus alert state does not provide Alertmanager's groups, routing, or silences.

## Runtime Settings

| Variable | Image default |
| --- | --- |
| `PROMETHEUS_URL` | `http://localhost:9090` |
| `OPENSEARCH_URL` | `https://localhost:9200` |
| `OPENSEARCH_LOG_READER_USERNAME` | `lab_log_reader` |
| `OPENSEARCH_LOG_READER_PASSWORD` | Required; no default |
| `OPENSEARCH_SSL_VERIFY` | `false`, for lab demo certificates only |
| `KUBECONFIG` | `/tmp/investigator.kubeconfig`; mount the credential file here |
| `CATALOG_URL` | Set by lab access preparation to `http://<kind-node-ip>:30081/catalog.json` |

Selected model-provider credentials and `OPENCODE_PASSWORD` are also required. Credentials remain environment references or runtime files; never embed them in URLs, image layers, or OpenCode configuration. `lab/investigator/.env` contains container inputs and the selected provider key. `lab/.env` is a separate host access export containing administrative credentials; never inject it into the container.

## Permissions and Native Behavior

- Prometheus exposes PromQL queries, labels, series, metadata, alerts, rules, targets, and embedded documentation. Reload, shutdown, and administrative data operations are not enabled. Automatic documentation updates are disabled. Its internal metrics listener uses an ephemeral loopback port.
- OpenSearch permits only `ListIndexTool`, `IndexMappingTool`, and `SearchIndexTool`. Writes and per-call connection overrides are disabled. Searches are capped at 50 hits, responses at 1 MiB, and connection requests at 15 seconds. The service account independently restricts reads to `lab-logs-*` and required monitoring operations.
- Kubernetes enables only pod listing/get/logs, events, and generic resource get/list. Read-only mode is enabled, Secret access is denied, and kubeconfig-view/exec/write tools are not exposed. RBAC, not MCP annotations, is the actual access boundary.

**OpenSearch startup dependency:** the unmodified v0.12.0 server retrieves API schemas from GitHub during initialization. The previous wrapper that suppressed this is removed. Outbound access is therefore needed for reliable native initialization; OpenCode allows up to 60 seconds for this MCP startup. Failed initialization does not make the OpenCode health check fail. There is no custom fallback or schema patching.

`OPENSEARCH_SSL_VERIFY=false` is a lab-only exception. This upstream version also uses the setting for schema-download TLS handling. Do not use it outside this disposable lab; prefer trusted certificates and verification.

## Kubernetes Access

The lab includes `lab/platform/components/40-investigator-access/manifests.yaml`, applied by the existing component installer. To add it to an already running lab without reinstalling anything:

```bash
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig apply -f lab/platform/components/40-investigator-access/manifests.yaml
```

It creates `system:serviceaccount:application:investigator` with read access to the lab's pods/logs, events, workloads, services, EndpointSlices, nodes, namespaces, storage resources, ingresses, and network policies. It grants no Secrets, exec, port-forward, or write permissions. Access is cluster-wide for these listed resource types; this is a lab policy, not a production authorization template.

The operator supplies a kubeconfig containing **only this identity**, an expiring service-account token, the lab API endpoint, and CA data. Use a static-token kubeconfig without executable authentication plugins. Do not copy the administrative kubeconfig or include additional cluster identities. Token creation/renewal happens outside the agent, using normal Kubernetes credential provisioning; no helper script is installed in the image.

Place the supplied file on host tmpfs before mounting it. For example:

```bash
credential_dir="$(mktemp -d /dev/shm/investigator.XXXXXX)"
install -m 0644 /path/to/investigator-only-kubeconfig "$credential_dir/kubeconfig"
```

The directory is private (mode 700); the bound file is readable by container UID 10001. Docker mounts only that file read-only, not the directory. Use `$credential_dir/kubeconfig` as the mount source and `/tmp/investigator.kubeconfig` as the destination. Keep its parent private and remove the temporary directory after stopping the investigator. `KUBECONFIG` identifies the path inside the container.

Verify the lab identity's authorization using the administrative client, without exposing its token:

```bash
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig auth can-i list pods --as=system:serviceaccount:application:investigator -n application
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig auth can-i get secrets --as=system:serviceaccount:application:investigator -n application
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig auth can-i delete pods --as=system:serviceaccount:application:investigator -n application
```

Expected answers: `yes`, `no`, `no`. MCP filtering and RBAC do not prevent a local shell from reading the credential file; strict credential isolation is not implemented.

## JSON Application Catalog

The `35-catalog` component deploys a ConfigMap, a non-root Python HTTP server, and a NodePort Service in namespace `catalog`. The server reads `/catalog/catalog.json` from the ConfigMap volume. No image rebuild is needed to change catalog records.

The catalog URL is `http://<kind-node-ip>:30081/catalog.json`. It is reachable from the workstation and the host-networked investigator. `make -C lab/platform env` exports the URL for host access; `prepare-access.py` sets it in the investigator's container input file. Regenerate these settings after recreating kind, because the node IP can change.

Edit `data.catalog.json` in `lab/platform/components/35-catalog/manifests.yaml` and apply it:

```bash
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig apply \
  -f lab/platform/components/35-catalog/manifests.yaml
```

The ConfigMap is mounted as a whole directory, without `subPath`. Kubernetes propagates updates to the mounted file, and subsequent HTTP requests read the new contents. Allow time for volume propagation; no pod restart is required. See [Kubernetes ConfigMap updates](https://kubernetes.io/docs/concepts/configuration/configmap/#mounted-configmaps-are-updated-automatically).

The catalog describes Orders, Inventory, PostgreSQL, and the traffic generator with ownership, dependency names, workload identifiers, and telemetry selectors. Keep records aligned with deployed resources. Do not put credentials or confidential data in this unauthenticated lab endpoint. Container health does not depend on catalog availability.
