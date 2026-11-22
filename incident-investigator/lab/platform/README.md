# Platform Lab

Provision a single-node kind cluster with Prometheus, Alertmanager, OpenSearch, OpenSearch Dashboards, Fluent Bit, a ConfigMap-backed HTTP catalog, and an order-processing application. The investigator runs outside Kubernetes. Platform scripts and kind configuration live under `setup/`; individual platform components live under `components/`. Application code, manifests, and installation live under [application/](application/README.md). The Makefile remains in this directory.

`setup/install.sh` installs namespaces, monitoring, OpenSearch, Dashboards, and Fluent Bit, then calls `application/install.sh` to build/load the application, apply its manifests, update the catalog and investigator RBAC, and validate application telemetry. Chart versions and Helm commands are defined in the platform script. OpenSearch's `configure.sh` runs inside its pod after deployment to configure users, roles, and indexes. Installation finishes with `setup/validate.sh`.

## Requirements

- Linux with rootful Docker Engine and permission to access its daemon.
- Bash, Make, kind **v0.33.0**, kubectl compatible with Kubernetes **1.35**, Helm 3 or 4, jq, OpenSSL, and curl.
- Internet access for charts and container images.
- Optional local CLI binaries can live in the ignored `lab/.state/bin/`; scripts add it to `PATH`. kind and kubectl were downloaded there and checksum-verified for the initial live deployment.
- Roughly 4–6 CPU cores, 10–12 GiB of available RAM, and 20 GiB free Docker disk space as an initial planning budget, not enforced minima.
- `vm.max_map_count >= 262144` in the kernel running Docker. Check with `sysctl vm.max_map_count`. If needed, explicitly run `sudo sysctl -w vm.max_map_count=262144`; this is a host-wide change, not persistent across reboot. The installer checks the value but never changes it. Docker Desktop requires configuring its Linux VM instead.

The node image is pinned by digest in `setup/kind.yaml`. Updating Kubernetes also requires updating the existing-cluster version check in `setup/install.sh`. See [kind installation](https://kind.sigs.k8s.io/docs/user/quick-start/) and [OpenSearch requirements](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/helm/).

## Usage

Setup scripts read optional `setup/.env`, using `setup/.env.example` as the documented template. It currently contains `LAB_CLUSTER=investigation-lab`; the same default is used when the file is absent. Use plain, unquoted `NAME=value` entries. Keep versions, ports, and component settings in `setup/kind.yaml` and `components/` values/manifests. The scripts do not source the host access file or container inputs.

From the repository root:

```bash
make -C lab/platform up
make -C lab/platform check
make -C lab/platform env
make -C lab/platform smoke
make -C lab/platform down CONFIRM=yes
```

`up` creates or reuses only `investigation-lab`, checks its version and kernel setting, installs each component, then runs validation. Failures stop installation and retain the cluster for diagnosis. Re-running it upgrades/reconciles the pinned releases and preserves existing credentials. You can also run `bash lab/platform/setup/install.sh` and `bash lab/platform/setup/validate.sh` directly.

`check` verifies namespaces, node readiness, Helm release status, workload rollouts, the eight localhost component NodePorts and the catalog NodePort at the kind node IP. OpenSearch must require authentication, Dashboards must serve its login page, and the remaining components must serve their readiness, health, or metrics endpoints. It then checks Kubernetes pod metrics in Prometheus and indexed log counts in OpenSearch. Empty telemetry results are retried up to 24 times with five-second waits; API errors fail immediately. This verifies telemetry presence, not freshness, application health, or investigation quality.

`smoke` creates a temporary logging pod and synthetic alert rule in `application`. It verifies the new log and Kubernetes metadata in OpenSearch, the pod metric in Prometheus, and the firing alert in Alertmanager. It removes both resources on exit; the resulting telemetry remains until retention or cluster deletion. This does not test the investigator agent.

Kubeconfig and Helm state remain under `lab/.state/`; commands explicitly target the lab context. The user's normal kubeconfig and Helm repositories are not changed. `down` requires confirmation and deletes the cluster, credentials, and all PVC data, but does not prune images or delete other clusters.

After creation, run `make -C lab/platform env` to generate the gitignored host access file `lab/.env` with mode `600`. It discovers localhost component URLs and the Kubernetes API endpoint, records the absolute administrative `KUBECONFIG` and `KUBE_CONTEXT`, and exports the OpenSearch administrator login for API/Dashboards access. If investigator inputs exist, it also exports the OpenCode URL and `OPENCODE_PASSWORD` (the username is always `opencode`). Investigator token expiry is retained when refreshing this file. Model keys, log-writer credentials, and Dashboards backend credentials are excluded. The file is for your host clients; do not inject it into the agent or use it as setup input. Regenerate after changing credentials or recreating the lab. Every variable is exported; load the file in Bash with `source lab/.env`.

```bash
kubectl --kubeconfig lab/.state/kubeconfig -n monitoring get pods,pvc
kubectl --kubeconfig lab/.state/kubeconfig -n monitoring logs daemonset/fluent-bit --tail=50
kubectl --kubeconfig lab/.state/kubeconfig -n monitoring logs opensearch-0 -c opensearch --tail=50
```

## Platform Configuration

- **Monitoring:** 15-second scrape/evaluation intervals; Prometheus retains 24 hours with a 2 GB size target and 3 GiB PVC. Alertmanager uses a 1 GiB PVC and sends no notifications. Grafana, default alert rules, and inaccessible control-plane scrape targets are disabled. Monitors and rules must carry `release: monitoring`.
- **Fluent Bit:** tails container logs, parses CRI records, and adds Kubernetes metadata. JSON fields are nested under `event`, retaining the original `log`. Dots in field names become underscores to avoid conflicts between Kubernetes labels such as `app` and `app.kubernetes.io/component`. Its own logs are excluded. Bounded buffers and tail offsets use `emptyDir`; restarts may replay logs or lose buffered records.
- **OpenSearch:** StatefulSet and Service named `opensearch`, pod `opensearch-0`, one node, 512 MiB heap, 2 GiB memory limit, 5 GiB PVC. `lab-logs-*` indexes have one shard and zero replicas. No automatic log retention is configured; monitor disk usage and recreate the lab between batches.
- **Dashboards:** one replica using the matching OpenSearch 3.9.0 chart/image, a 512 MiB JavaScript heap, and 1 GiB container memory limit. Its backend uses a separate `kibanaserver` credential, not the administrator password. Sessions use a random cookie encryption key stored in the same Secret.
- **Storage:** kind's `standard` local-path storage survives pod restarts, not cluster deletion. All nodes share workstation resources and the host kernel.

## Localhost Access

The host URLs below also work inside the investigator container with Linux `--network host`. Ordinary bridge-network containers cannot use these localhost URLs; Kubernetes service DNS names are not normally available outside the cluster.

| Endpoint | Host URL | Service NodePort |
| --- | --- | --- |
| OpenSearch REST API | `https://localhost:9200` | `opensearch:30920` |
| OpenSearch Dashboards | `http://localhost:5601` | `opensearch-dashboards:30561` |
| Prometheus UI/API | `http://localhost:9090` | `monitoring-prometheus:30090` |
| Alertmanager UI/API | `http://localhost:9093` | `monitoring-alertmanager:30903` |
| Fluent Bit health/metrics API | `http://localhost:2020/api/v1/health` | `fluent-bit:30020` |
| Kubernetes state metrics | `http://localhost:8080/metrics` | `monitoring-kube-state-metrics:30080` |
| Node exporter metrics | `http://localhost:9100/metrics` | `monitoring-prometheus-node-exporter:30100` |
| Prometheus operator metrics | `https://localhost:9443/metrics` | `monitoring-operator:30443` |
| Application catalog | `http://<kind-node-ip>:30081/catalog.json` | `catalog/catalog:30081` |

`setup/kind.yaml` publishes these NodePorts on `127.0.0.1` only. No proxy container or port-forward process is needed. The operator uses a lab-generated TLS certificate; use `curl -k` for its metrics endpoint. Prometheus, Alertmanager, and the diagnostic endpoints require no login. These host bindings do not isolate access from other containers on the kind Docker network.

Every installed monitoring/logging component has its user-facing API or diagnostic endpoint exposed above. Internal OpenSearch transport, Alertmanager peer traffic, configuration reloaders, admission webhooks, and auxiliary chart ports are not separately published. Kubernetes API access remains available through the generated kubeconfig; DNS, kubelet, and storage-provisioner endpoints stay internal. Grafana is disabled. The catalog runs in its own namespace. All application Services remain internal, with no NodePorts or host endpoint variables. The investigator uses OpenSearch, Prometheus, Kubernetes, and the catalog for application evidence; operator validation submits an in-cluster request using administrator-authorized pod execution.

Port mappings are set when the kind node is created. If an existing cluster lacks them, `make up` stops with a recreation message. Explicitly run `make -C lab/platform down CONFIRM=yes` followed by `make -C lab/platform up` to recreate it; this deletes its existing data.

Open Dashboards and sign in as **`admin`**. Retrieve its generated password locally:

```bash
lab/.state/bin/kubectl --kubeconfig lab/.state/kubeconfig -n monitoring \
  get secret opensearch-admin -o jsonpath='{.data.password}' | base64 --decode
```

If you installed kubectl globally, use `kubectl` instead of `lab/.state/bin/kubectl`. Choose the Global tenant, create an index pattern named `lab-logs-*` with `@timestamp` as its time field, then open Discover. Logs from `make smoke` remain searchable after its temporary application pod is removed. Filter on `kubernetes.namespace_name: application` to focus on application logs.

For API access, `curl -k -u admin https://localhost:9200` prompts for the same password; `-k` accepts the lab's demo TLS certificate. Prometheus and Alertmanager are available directly at the URLs above.

The catalog is served by a small Python HTTP container from the `catalog` ConfigMap. It uses NodePort 30081 on the kind node IP, so adding it does not require changing the node's localhost port mappings. `make -C lab/platform env` discovers and exports its full `CATALOG_URL`, which also works from the investigator's host network. Edit the JSON in the [catalog ConfigMap](components/35-catalog/manifests.yaml) and reapply the manifest; the mounted file updates without an image rebuild. Kubernetes API access uses the endpoint and CA in `lab/.state/kubeconfig`; `make -C lab/platform env` records its dynamically allocated port as `KUBERNETES_API_URL`.

## Credentials and Security

The `40-investigator-access` component creates the `application/investigator` service account with read access to selected cluster resources. It cannot read Secrets, execute in pods, or modify resources. Supply an expiring token in a separate investigator-only kubeconfig as described in [investigator access preparation](../investigator/README.md#prepare); the lab's administrative kubeconfig must stay outside the agent.

The OpenSearch installer generates passwords directly into Kubernetes Secrets through stdin, never into source files or Helm values. Existing Secrets are reused:

- `opensearch-admin`: bootstrap administrator.
- `opensearch-log-writer`: the `lab_log_writer` user; Fluent Bit can create/index `lab-logs-*` data.
- `opensearch-log-reader`: the `lab_log_reader` user; log reads and monitoring, without write permission.
- `opensearch-dashboards-server`: generated password for the built-in `kibanaserver` service account and a separate random session-cookie key. This account is for the Dashboards backend; browser users sign in as `admin`.

`configure.sh` runs inside the OpenSearch pod after Helm installation, using its REST API to configure users, role mappings, and the index template before Dashboards and Fluent Bit start. The reserved `kibanaserver` account's password is updated with the lab's demo admin certificate; writer/reader management uses the admin password. Do not rotate Secrets independently of OpenSearch users.

OpenSearch uses **demo security configuration and certificates**; bootstrap, Fluent Bit, and Dashboards skip backend TLS verification. The browser-facing Dashboards endpoint uses HTTP bound to localhost. Prometheus and Alertmanager have no application authentication. This is a local lab, not a hardened deployment: do not expose it to the LAN or use sensitive data. Secrets and telemetry persist in kind node storage, not guaranteed memory-only storage. Docker/kubeconfig access grants control of the lab; never mount this kubeconfig into the investigator. Namespaces are organizational, not security boundaries.
