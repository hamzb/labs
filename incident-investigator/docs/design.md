# Incident Investigator — Design

This is a specific local investigator, not a general-purpose tool installation framework. Its fixed integrations are Prometheus, OpenSearch, Kubernetes, and an HTTP JSON application catalog. See [tool details](tools.md) and [specifications](specs.md).

## 1. Image and Runtime

Extend the digest-pinned OpenCode 2.3.0 Alpine image. The Dockerfile explicitly installs pinned Python dependencies and checksum-verified Prometheus/Kubernetes binaries. OpenCode launches these unmodified MCP servers through their documented stdio entrypoints. There are no wrappers, setup/check hooks, tool installers at runtime, or Compose files.

Run as UID/GID 10001 using `docker run --init --network host`, a read-only image, dropped capabilities, and persistent host mounts for `/home/investigator/.local` and `/workspace`. Home configuration/cache and `/tmp` remain memory-backed. OpenCode listens only on `127.0.0.1:4096`. The init process handles child reaping; the entrypoint execs OpenCode, so signals and exit status propagate directly.

## 2. Files

| Repository path | Purpose |
| --- | --- |
| `build/Dockerfile` | Explicit dependency and binary installation |
| `build/requirements.txt` | Python MCP dependencies |
| `build/config/opencode.json` | Common OpenCode/provider settings and exactly three MCP entries |
| `build/config/model-profiles.json` | Default profile and model assignments |
| `build/config/{opensearch.yaml,kubernetes.toml}` | Native MCP permissions and settings |
| `build/instructions/{main,tools}/` | Main and tool usage instruction sources |
| `build/scripts/compile_profiles.py` | Profile compilation and runtime model overrides |
| `build/scripts/compile_instructions.py` | Build-time instruction merging |
| `build/scripts/agent.py` | Thin entrypoint and OpenCode-only health command |
| `build/tests/` | Development tests, not runtime checks |

Image files live under `/opt/investigator/`; `/workspace/` holds persistent investigation artifacts and the prebuilt merged instructions. No tool installation/discovery abstraction is provided.

## 3. Configuration and Instructions

The compiler uses native V2 `providers`, `agents`, ordered `permissions`/`policies`, and `mcp.servers`. The compiler combines common OpenCode settings with each model profile and packages complete configurations under `config/profiles/`. Profiles select the main model, small utility model, and general/explore subagent models. They cannot change tools, permissions, or instructions. Native provider policies allow only the profile's providers. Model assignments are explicit; V2 may still list additional catalog models from those providers because V1 model whitelists are unsupported. The small-model assignment configures the built-in title agent. There is no automatic router, ensemble, or provider fallback.

At startup, `INVESTIGATOR_MODEL_PROFILE` selects a packaged profile, defaulting to `openai`. Optional `INVESTIGATOR_MODEL`, `INVESTIGATOR_SMALL_MODEL`, `INVESTIGATOR_GENERAL_MODEL`, and `INVESTIGATOR_EXPLORE_MODEL` override model assignments. When supplied, startup generates validated configuration and provider model catalogs under `/tmp/investigator-config/profiles/`; omitted assignments retain packaged defaults. Required `{env:NAME}` references and `OPENCODE_PASSWORD` must be nonempty; the kubeconfig credential file must be readable. Runtime OpenCode configuration replacement and project configuration discovery remain disabled. No external plugins are configured; V2's built-in runtime behavior is retained.

At image build time, concatenate all UTF-8 text files from `instructions/main/`, then `instructions/tools/`, sorting paths lexically within each group and retaining source headings. Store the result at `/opt/investigator/instructions/AGENTS.md`. Startup copies that prebuilt file to `/workspace/AGENTS.md`, replacing instructions left by an older image; OpenCode references it explicitly. No runtime merging occurs. Sources are additive; conflicting instructions require operator correction.

## 4. Fixed Tools and Credentials

- **Prometheus:** native binary with read-only query/discovery flags. Uses the localhost URL supplied through an environment variable.
- **OpenSearch:** documented Python entrypoint with single-cluster environment settings and packaged read-only tool filters. Uses the log-reader account. Native upstream initialization may retrieve API schemas from GitHub; no custom code suppresses or replaces that behavior.
- **Kubernetes:** native binary with packaged TOML settings enabling six read operations and denying Secrets. The operator supplies an investigator-only kubeconfig as a read-only runtime credential file, preferably from host tmpfs. It contains the API endpoint and CA; no agent script generates or rewrites it.
- **Catalog:** curl/jq against the ConfigMap-backed JSON HTTP service deployed in the lab's `catalog` namespace. NodePort 30081 on the kind node IP is reachable through the investigator's host network. No catalog MCP server is needed.

Alertmanager remains in the lab but has no investigator MCP integration. Do not interpret Prometheus alert state as Alertmanager routing/grouping/silence information.

Credentials are runtime environment variables or memory-backed files, never build inputs or literal MCP configuration values. External service-account roles and Kubernetes RBAC enforce least privilege; MCP settings provide additional restrictions. The lab packages a specific read-only investigator ServiceAccount/ClusterRole/Binding.

**Credential isolation remains unresolved:** shell tools running as the same user can read injected credentials or kubeconfig. Instructions and output suppression are not a security boundary. Do not claim strict non-disclosure enforcement or run this as a shared server. Host networking also permits access to other workstation-local services.

## 5. Startup and Use

1. Select the packaged model profile and validate required settings/file readability without printing credential values.
2. Install the prebuilt instructions into the workspace and set the configuration path internally.
3. Exec `opencode serve` from `/workspace`, suppressing raw process output.
4. Docker health checks only authenticated `/api/info`, requiring version 2.3.0 and a valid process ID; it does not probe models or evidence sources.
5. The host OpenCode 2.3.0 client connects with `opencode --server <url>` and `OPENCODE_PASSWORD`. The HTTP Basic username is always `opencode`. Users supply incident context and manage investigations as separate native sessions.

There is no separate validation command or per-tool setup/check program. Dependency failures are reported during investigations rather than preventing startup. A healthy container means OpenCode is available, not that every model account or evidence source is working.

## 6. Tests and Follow-up Work

Unit tests cover profile compilation, required settings, instruction merging, startup/health, and native permission configuration. Docker smoke tests use `docker run`, real MCP servers, fake model/evidence APIs, and synthetic credentials. They verify direct entrypoints, useful reads, denied operations, model assignment, credential canaries, and startup with evidence sources unavailable. No paid model requests are made.

V2 automatically migrates V1 history; keep a stopped-state backup before the first upgrade and restore it before rolling back. The lab binds `lab/investigator/state/opencode/` to `/home/investigator/.local` and `state/workspace/` to `/workspace`. OpenCode's session database is under `.local/share/opencode`; associated local state is under `.local/state/opencode`. These mounts preserve history and files across container replacement without runtime config changes. Directories are owned by UID/GID 10001 and gitignored. Use a single writer and stop the investigator before filesystem backups. Native session persistence does not implement a curated incident database or long-term investigation memory. Those features and an evaluation runner with known faults and expected conclusions remain follow-up work.
