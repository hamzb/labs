# Investigator Tools

The image contains a fixed toolset. OpenCode starts each MCP server directly over stdio through native V2 `mcp.servers` entries; no wrapper or setup/check script participates. Each entry sets `codemode: false` to retain direct tool exposure and explicit startup, catalog, and execution timeouts.

| System | Packaged server | Native configuration |
| --- | --- | --- |
| Prometheus | [prometheus/prometheus-mcp](https://github.com/prometheus/prometheus-mcp), v0.18.0 | Read-only query/discovery flags in OpenCode's command |
| OpenSearch | [opensearch-project/opensearch-mcp-server-py](https://github.com/opensearch-project/opensearch-mcp-server-py), v0.12.0 | Single-cluster mode, environment references, `config/opensearch.yaml` |
| Kubernetes | [containers/kubernetes-mcp-server](https://github.com/containers/kubernetes-mcp-server/tree/v0.1.2), v0.1.2 | `config/kubernetes.toml`, pod service account |
| Application catalog | curl and jq | ConfigMap-backed HTTP JSON service at `CATALOG_URL` |

The Dockerfile explicitly installs the two checksum-verified binaries and Python requirements. Alpine's `gcompat` supports the published Kubernetes binary; scientific Python dependencies required by OpenSearch come from Alpine packages. The Python MCP SDK is pinned to 2.3.0. Other transitive dependencies are resolved during the build.

Alertmanager remains installed in the lab but is not an investigator MCP integration. Prometheus alert state does not provide Alertmanager's groups, routing, or silences.

## Runtime Settings

| Variable | Lab Deployment setting |
| --- | --- |
| `PROMETHEUS_URL` | `http://monitoring-prometheus.monitoring.svc:9090` |
| `OPENSEARCH_URL` | `https://opensearch.monitoring.svc:9200` |
| `OPENSEARCH_LOG_READER_USERNAME` | `lab_log_reader` |
| `OPENSEARCH_LOG_READER_PASSWORD` | Required; no default |
| `OPENSEARCH_SSL_VERIFY` | `false`, for lab demo certificates only |
| `KUBECONFIG` | Unset in the Deployment; the Kubernetes client discovers the API endpoint and reads the pod’s projected token and CA |
| `CATALOG_URL` | `http://catalog.catalog.svc:8080/catalog.json` |

Selected model-provider credentials and `OPENCODE_PASSWORD` are also required. Credentials remain environment references or runtime files; never embed them in URLs, image layers, or OpenCode configuration. `lab/investigator/.env` supplies model settings to deployment preparation; the OpenSearch reader password comes from the monitoring namespace. The host-only `lab/.env` contains administrative settings.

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

The pod sets `serviceAccountName: investigator` and overrides the account’s automount default to request a projected token. The Kubernetes MCP server uses in-cluster discovery. Its existing tool allowlist still applies.

Verify the lab identity's authorization using the administrative client, without exposing its token:

```bash
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig auth can-i list pods --as=system:serviceaccount:application:investigator -n application
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig auth can-i get secrets --as=system:serviceaccount:application:investigator -n application
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig auth can-i delete pods --as=system:serviceaccount:application:investigator -n application
```

Expected answers: `yes`, `no`, `no`. MCP filtering and RBAC do not prevent a local shell from reading the credential file; strict credential isolation is not implemented.

## JSON Application Catalog

The `35-catalog` component deploys a ConfigMap, a non-root Python HTTP server, and a NodePort Service in namespace `catalog`. The server reads `/catalog/catalog.json` from the ConfigMap volume. No image rebuild is needed to change catalog records.

The pod reads `http://catalog.catalog.svc:8080/catalog.json`. The workstation can use the NodePort URL exported by `make -C lab/platform env`.

Edit `data.catalog.json` in `lab/platform/components/35-catalog/manifests.yaml` and apply it:

```bash
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig apply \
  -f lab/platform/components/35-catalog/manifests.yaml
```

The ConfigMap is mounted as a whole directory, without `subPath`. Kubernetes propagates updates to the mounted file, and subsequent HTTP requests read the new contents. Allow time for volume propagation; no pod restart is required. See [Kubernetes ConfigMap updates](https://kubernetes.io/docs/concepts/configuration/configmap/#mounted-configmaps-are-updated-automatically).

The catalog describes Orders, Inventory, PostgreSQL, and the traffic generator with ownership, dependency names, workload identifiers, and telemetry selectors. Keep records aligned with deployed resources. Do not put credentials or confidential data in this unauthenticated lab endpoint. Container health does not depend on catalog availability.
