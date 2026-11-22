# Incident Investigation Lab

A local platform lab and a separate investigator container, organized for repeatable experiments and article examples. The [order-processing application](platform/application/README.md) supplies a healthy baseline for the [three investigation scenarios](investigator/fault_test_scenarios/README.md). All three fault scenarios have timed injection scripts. The catalog HTTP service describes application components and telemetry.

```text
lab/
  platform/
    Makefile               Platform lifecycle commands
    components/            Kubernetes manifests, Helm values, OpenSearch configuration
    application/           Orders, Inventory, PostgreSQL, traffic, and application checks
    setup/
      kind.yaml            Cluster topology and pinned node image
      install.sh           Create/reuse kind and install components
      validate.sh          Readiness, endpoints, and telemetry checks
      smoke.sh             Fresh log, metric, and alert delivery check
      export-env.sh        Export platform endpoints and credentials
      common.sh            Shared lab paths and context
      .env.example         Tracked setup variable template
      .env                 Gitignored platform setup inputs
  investigator/            Manual container execution and testing
    README.md
    .env.example           Tracked runtime template
    .env                   Gitignored container inputs and credentials
    kubeconfig             Gitignored investigator-only credentials
    fault_test_scenarios/  Scenario guide and operator fault scripts
    fault_test_results/    Gitignored transcripts and investigation evidence
    state/                 Gitignored persistent sessions and workspace
  .state/                  Gitignored admin kubeconfig, local binaries, Helm state
  .env                     Gitignored host access endpoints and login credentials
```

Start with [platform prerequisites and configuration](platform/README.md), then run from the repository root:

```bash
make -C lab/platform up
make -C lab/platform check
make -C lab/platform smoke
make -C lab/platform env
```

`up` creates or reconciles the platform and checks readiness. `smoke` creates temporary resources to check log, metric, and alert delivery, then removes them.

Follow [investigator run instructions](investigator/README.md) to build and execute the agent against the lab. This uses separate read-only credentials; never inject the platform's full `.env` or administrative kubeconfig into the agent. The catalog JSON is served from a ConfigMap by the `35-catalog` component over HTTP.

The environment files have separate scopes:

| File | Consumed by | Contents |
| --- | --- | --- |
| `platform/setup/.env` | Platform setup scripts | Cluster name (`LAB_CLUSTER`); manifests and Helm values hold component settings |
| `investigator/.env` | Docker `--env-file` | Selected model credentials, OpenCode server password, MCP endpoints and reader credentials, container kubeconfig path |
| `.env` | Your host shell and clients | Component URLs, admin kubeconfig path/context, OpenSearch admin login, OpenCode URL/login, investigator token expiry |

`make -C lab/platform env` generates the host access file from the live platform and current investigator settings. After building the investigator image, `prepare-access.py` initializes its persistent directories, generates credentials, and updates the OpenCode login and token expiry in the host access file. Source only `lab/.env` for host access; never pass it into the container. The OpenCode password and shared endpoint values appear in both files because both the server and its clients need them. Model API keys remain only in the container input file; writer and Dashboards backend credentials remain in Kubernetes Secrets.

Sensitive files and investigator results are explicitly gitignored. These files persist on disk; ignore rules do not encrypt them. Review and sanitize any evidence before publishing it in an article.

To delete the kind cluster and all its PVC data:

```bash
make -C lab/platform down CONFIRM=yes
```

Local exported credentials and investigator files remain after teardown. Regenerate credentials after recreating the cluster.
