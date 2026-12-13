# Order-processing application

Small HTTP services and PostgreSQL provide real dependency calls, transactions, and telemetry for the [three investigation scenarios](../../investigator-setup/fault_test_scenarios/README.md). This directory installs the healthy baseline and includes timed injections for all three scenarios.

```text
traffic → orders → inventory → postgres
```

Orders accepts `POST /orders` with `{"sku":"keyboard","quantity":1}`. Inventory reserves stock in a transaction and persists the reservation. Both services propagate `X-Request-ID`, expose `/metrics`, `/healthz`, and `/readyz`, and emit structured JSON to stdout. A repeated reservation ID with the same item is idempotent; Orders generates a new ID for each submitted order and does not automatically retry.

Products are `keyboard`, `mouse`, and `monitor`, each initialized with one billion units to avoid routine stock depletion during tests. Quantity must be an integer from 1 to 10. Reservations persist and consume storage; monitor the 1 GiB database volume during extended runs.

## Files

| Path | Purpose |
| --- | --- |
| `src/server.py` | Orders and Inventory handlers; selected by `SERVICE_NAME` |
| `src/traffic.py` | One request in flight, targeting one order/second when healthy |
| `src/telemetry.py` | Structured logs and Prometheus counters/histograms |
| `manifests/` | Kubernetes workloads, Services, schema ConfigMap, ServiceMonitor, and alert rules |
| `install.sh` | Build, load into kind, generate/reuse credentials, apply manifests, validate |
| `check.sh` | Check rollouts, submit an order, verify metrics scraping and indexed logs |
| `tests/test_application.py` | Integration tests for disposable service/database containers |
| `tests/run.sh` | Build the image, run isolated integration tests, and remove fixtures |

## Install and validate

From the repository root, with the platform already installed:

```bash
make -C lab/platform application
make -C lab/platform application-check
```

`make -C lab/platform up` also installs the application during full platform provisioning. The installer builds `incident-investigator-application:local` and loads it into kind; no registry is required. Reapplying preserves the database Secret and persistent volume, restores baseline workload specifications, and restarts the APIs and traffic generator to use rebuilt code. It is not intended to preserve an active injected fault.

The initializer runs only against an empty database volume. Changing `01-schema.sql` does not migrate an existing database. Preserve the Secret while retaining its database volume; generating replacement credentials alone does not update existing database roles.

All application Services use internal ClusterIP addresses. No application NodePorts or host endpoint variables are provided. The traffic generator calls Orders inside Kubernetes. The operator's validation script submits an order from the traffic pod using administrator-authorized pod execution; that capability is not granted to the investigator.

The investigator collects application evidence through OpenSearch, Prometheus, Kubernetes, and the catalog. It must not fetch application health, readiness, metrics, or business endpoints directly. Readiness comes from Kubernetes pod conditions; metrics and alerts come from Prometheus. The catalog remains an approved HTTP source. These are instruction and RBAC boundaries, not complete network isolation: the agent pod can reach other ClusterIP Services unless a network policy restricts egress.

## Evidence

- `application_http_requests_total{service="orders"}` records completed requests by method, route, and status. The same metric on `service="traffic"` records the client's observations, including `transport_error`.
- `application_http_request_duration_seconds_bucket` measures HTTP latency.
- `application_dependency_requests_total` and `application_dependency_duration_seconds_bucket` measure Inventory HTTP calls and database operations, including connection establishment.
- Prometheus adds namespace/job labels through the ServiceMonitor. Alert rules detect Orders error ratio above 10% and p95 latency above one second, sustained for one minute over a two-minute rate window. Alerts therefore take time to fire.
- JSON log fields are indexed under `event`, for example `event.service`, `event.request_id`, and `event.error_category`. PostgreSQL emits native text logs under `log`, selected by `kubernetes.labels.app: postgres`.
- The platform catalog ConfigMap describes all four components and their telemetry selectors. Reapplying it updates the HTTP catalog after Kubernetes propagates the mounted ConfigMap.

Liveness and readiness test the Python service process, not dependencies. A service can remain ready while its requests fail; this is intentional evidence for the investigation scenarios. Inventory uses a fresh database connection per reservation, a two-second connection timeout, three-second lock timeout, and five-second statement timeout. Orders waits up to eight seconds for Inventory. Traffic waits up to ten seconds and lowers its request rate during slow responses rather than accumulating concurrent work.

## Credentials and resource limits

Installation generates separate random PostgreSQL administrator and Inventory passwords in the `application-database` Secret. Inventory's database role can read/update stock and insert/read reservations; it cannot administer PostgreSQL. Only Inventory receives the application password. The investigator receives neither database credential, and its Kubernetes role cannot read Secrets. PostgreSQL starts with 30 connection slots, including its default reserved administrative slots, and logs lock waits after 500 ms.

API containers run as UID 10001 with read-only filesystems and dropped capabilities. The official PostgreSQL image performs its normal data-directory initialization and privilege drop. Memory limits are 128 MiB for each API, 96 MiB for traffic, and 256 MiB for PostgreSQL; tune these if the workstation cannot establish a healthy baseline. No fault is enabled at startup.

## Scenario 1: incorrect Inventory endpoint

From the repository root, run the timed fault in an operator terminal:

```bash
bash lab/investigator-setup/fault_test_scenarios/wrong-inventory-endpoint.sh
```

The script verifies successful orders, changes the Orders dependency URL, verifies HTTP 502 responses, and prints the fault confirmation and scheduled recovery timestamps in UTC. The default fault window is 900 seconds; an optional argument sets 60–3600 seconds. Keep the script running. It restores the original URL on normal completion or a handled interruption, waits for the rollout, and verifies successful orders. Host failure or forced process termination can prevent automatic recovery.

Start the investigator during the fault window using only the symptoms and confirmation time. After recovery, ask it to verify fresh application evidence. Early manual recovery is possible with the administrative kubeconfig by restoring `INVENTORY_URL=http://inventory:8080` on `deployment/orders`; the script preserves unrelated endpoint changes instead of overwriting them.

## Scenario 2: blocked database transactions

```bash
bash lab/investigator-setup/fault_test_scenarios/slow-database-transaction.sh
```

The operator script verifies a successful order, opens a PostgreSQL transaction with row locks on all products, and holds it for 900 seconds by default. Inventory's three-second lock timeout produces database timeout evidence and failed Orders requests while pods remain ready. No stock values or workload configuration are changed. The transaction rolls back automatically after the server-side sleep; a statement timeout provides an additional bound. The script confirms the active lock, verifies an order failure, and verifies a successful order after release. A handled interruption terminates only this run's maintenance session to release its locks early.

## Scenario 3: insufficient Inventory memory

```bash
bash lab/investigator-setup/fault_test_scenarios/low-inventory-memory.sh
```

The operator script saves Inventory's resource settings and rollout strategy under the private `lab/.state/` directory, then lowers its memory limit to 16 MiB and request to 8 MiB. It temporarily selects `Recreate` so the healthy old pod does not mask the failing replacement. The script confirms `OOMKilled`, verifies order failures, and restores the saved settings after 900 seconds from injection. An optional argument selects 60–3600 seconds. It verifies readiness and a successful order after recovery. Keep the operator process running; host failure or forced termination can prevent restoration. The saved settings are retained if recovery fails.

## Integration tests

From the repository root:

```bash
bash lab/platform/application/tests/run.sh
```

The runner builds the application image, starts disposable Orders, Inventory, and PostgreSQL containers on an isolated network, generates temporary credentials, executes the tests, and removes the containers and database volume. It does not connect to the Kubernetes lab.

The tests submit orders, inspect stock, and hold a short database lock. Use a disposable database, not the active investigation lab. No OpenAI requests are involved.
