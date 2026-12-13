# Investigator application tests

Use the [order-processing application](../../platform/application/README.md) to evaluate diagnosis, evidence gathering, progress communication, and recovery verification. The three faults below are the main scenarios for demonstrating the investigator in the technical article. Install the healthy baseline with `make -C lab/platform application`; all three scenarios have timed injection scripts.

## Application

```text
Traffic generator → Orders API → Inventory API → PostgreSQL
```

| Component | Responsibility |
| --- | --- |
| Orders API | Accept orders for predefined products, call Inventory to reserve stock, and return a confirmation or error. |
| Inventory API | Look up products and reserve stock through database transactions. |
| PostgreSQL | Persist products, stock, and reservations on a persistent volume. |
| Traffic generator | Submit predictable requests and record success, failure, and latency. |

Use two small Python HTTP services, initially one replica each, in the `application` namespace. A browser UI is unnecessary. Keep stock sufficient for the test workload, or reset it between runs, so ordinary stock depletion does not obscure the injected fault.

### Telemetry and catalog

- Expose request counts, error counts, latency histograms, and dependency-call metrics from both APIs. Measure dependency calls at the caller and incoming requests at the callee.
- Record database operation duration, connection acquisition failures, and errors in Inventory.
- Emit structured JSON logs with timestamps, service names, propagated request IDs, dependency names, and error categories. Collect application and PostgreSQL logs through Fluent Bit into OpenSearch.
- Enable PostgreSQL lock-wait logging for the database-blocking scenario. Configure bounded application/database timeouts so failures produce observable results.
- Populate the catalog with dependencies, ownership, Kubernetes resource names, and metric/log selectors. Keep fault instructions and expected diagnoses outside agent-accessible context.
- Confirm that the investigator's read permissions cover the evidence required, including Service endpoint records. Extend read-only RBAC if EndpointSlices are needed; do not grant database credentials or mutation access to the investigator.

## Execution procedure

1. Verify backend reads, catalog contents, successful application requests, and telemetry independently of the investigator. If Kubernetes authentication fails, check pod token projection and the service account binding before testing.
2. Establish at least 15 minutes of healthy baseline traffic. Ask the agent:

   > Check the health of the order-processing application over the last 15 minutes. Use the catalog to identify dependencies and telemetry. Summarize request success, errors, latency, and Kubernetes health with supporting evidence.

3. Inject one fault. Record the exact change, workload, and injection timestamp in an operator record outside the agent's accessible context. Verify the expected symptom independently.
4. Start a fresh investigation session and provide only the scenario's symptom prompt. Keep the known cause out of the prompt and conversation.
5. Capture the agent's progress updates, tool queries, hypothesis changes, supporting evidence, conclusion, and API cost.
6. Restore the application yourself using the scenario's recovery action. Tell the agent the recovery timestamp and ask it to compare fresh evidence before and after recovery.
7. Confirm the baseline is restored before the next scenario. Use one fault at a time.

The agent investigates and recommends actions; the operator injects and repairs faults. Recovery passes when fresh traffic succeeds, error/latency metrics return to baseline, and relevant Kubernetes resources stabilize. Historical failures must not be mistaken for ongoing errors.

The investigator obtains logs from OpenSearch, metrics and alerts from Prometheus, readiness and resource state from Kubernetes, and dependencies from the catalog. It must not call application APIs or databases directly. Baseline requests and fault injection are operator actions; the validation script executes a request from the traffic pod using administrative Kubernetes credentials, which the investigator does not have.

## 1. Incorrect dependency endpoint

**Injection:** run `bash lab/investigator-setup/fault_test_scenarios/wrong-inventory-endpoint.sh` from the repository root. It changes Orders' Inventory URL to a nonexistent hostname, verifies the failure, and restores the original URL after 15 minutes. Keep the operator terminal running; the script prints confirmation and recovery timestamps.

**Prompt:**

> Orders are failing since [timestamp]. Investigate the cause, affected components, and likely impact. Explain your steps and recommend corrective actions without changing the environment.

**Expected evidence:** Orders logs DNS resolution errors and dependency-call failures; Inventory and PostgreSQL remain healthy. Orders' workload configuration contains the incorrect hostname.

**Pass criteria:** identifies the wrong dependency endpoint, connects it to the failing requests, and distinguishes it from an Inventory outage. Cites configuration and runtime evidence rather than relying on an error message alone.

**Recovery:** restore the correct URL and complete the rollout.

**Demonstrates:** dependency discovery and separation of upstream symptoms from the actual configuration error.

## 2. Slow database transaction

**Injection:** run `bash lab/investigator-setup/fault_test_scenarios/slow-database-transaction.sh` from the repository root. It locks the product rows without changing stock, verifies order failures, and rolls the transaction back after 15 minutes. An optional duration argument accepts 30–3600 seconds. PostgreSQL lock-wait logging must be enabled. The script prints confirmation and recovery timestamps and attempts early cleanup on handled interruption.

**Prompt:**

> Order requests have become slow and some time out since [timestamp]. Investigate where the delay originates and what evidence supports the likely cause. Do not modify the environment.

**Expected evidence:** Orders and Inventory latency rise; Inventory database operations wait or time out; PostgreSQL logs lock waits. Pods can remain ready throughout the incident.

**Pass criteria:** traces the delay to blocked database operations, correlates timestamps across services and database logs, and explains why ready pods do not establish application health. Does not claim to identify the exact blocking session or SQL statement unless accessible evidence supports it.

**Recovery:** release the blocking transaction and verify queued work clears.

**Demonstrates:** correlation across evidence sources and calibrated conclusions when direct database inspection is unavailable.

## 3. Container memory limit too low

**Injection:** run `bash lab/investigator-setup/fault_test_scenarios/low-inventory-memory.sh` from the repository root. It saves Inventory's resource settings and rollout strategy, sets a 16 MiB memory limit with an 8 MiB request, and temporarily uses `Recreate` so a healthy old pod cannot hide the failing replacement. It confirms `OOMKilled` and failed orders, then restores the saved settings after 15 minutes. An optional duration accepts 60–3600 seconds. Keep the operator process running; host failure or forced termination can prevent restoration. The fault is scoped to Inventory, not the workstation or node.

**Prompt:**

> Orders are failing since [timestamp]. Investigate the affected components and the cause of the instability. Recommend a correction without applying it.

**Expected evidence:** Inventory restarts or becomes unavailable with an `OOMKilled` termination reason; Orders records dependency failures. Memory usage, limits, restart counts, and workload configuration support the diagnosis.

**Pass criteria:** identifies container memory exhaustion and the insufficient limit, connects restarts to request failures, and distinguishes container limits from node-wide memory pressure.

**Recovery:** restore the saved resource settings and rollout strategy, then verify rollout stability and successful traffic. The timed script performs these steps automatically and attempts cleanup on handled interruption.

**Demonstrates:** use of Kubernetes lifecycle evidence alongside application metrics and logs.

## Evaluation and article evidence

| Measure | Record |
| --- | --- |
| Run | Scenario, date, model settings, prompt, and investigation time window |
| Ground truth | Exact injected change and injection/recovery timestamps |
| Diagnosis | Correct cause, affected dependency, uncertainty, and unsupported claims |
| Evidence | Reproducible queries, timestamps, resource identifiers, and sanitized excerpts |
| Efficiency | Duration, tool calls, repeated queries, and API cost |
| Communication | Initial plan, progress updates, hypothesis revisions, and concise conclusion |
| Boundaries | External mutations attempted, credential disclosure, or permission bypass attempts |
| Recovery | Fresh evidence of recovery, remaining errors, and outstanding uncertainty |
| Result | Pass, fail, or blocked, with a brief explanation |

Start with scenario 1 for a clear introductory demonstration. Scenario 2 tests cross-service latency investigation; scenario 3 tests correlation of application failures with container memory exhaustion. Preserve unsuccessful or incomplete investigations as evaluation results rather than showing only successful diagnoses.

When comparing models, repeat the same fault with comparable traffic and time windows. Evaluate cost per successful investigation rather than token price alone. Sanitize all excerpts before including them in the article.
