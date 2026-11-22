# Incident Investigator

A specific OpenCode investigator image with **Prometheus, OpenSearch, and Kubernetes MCP servers**, plus curl/jq for an HTTP JSON application catalog. The servers run directly through their documented entrypoints. There are no wrappers, setup hooks, per-tool checks, or Compose files.

The current implementation is local and single-user. Long-term incident memory and investigation-quality evaluation are not implemented.

## Layout

```text
lab/                         Kubernetes monitoring lab and read-only investigator RBAC
build/
  Dockerfile                 Installs the fixed tools and MCP servers
  requirements.txt           Pinned Python dependencies
  config/                    OpenCode settings, model profiles, and native MCP settings
  instructions/              main/ and tools/ instruction files
  scripts/
    agent.py                 Profile selection, instruction installation, startup, and health
    compile_profiles.py      Model-profile compilation and runtime overrides
    compile_instructions.py  Build-time instruction merging
  tests/                     Unit tests and Docker-only smoke tests
```

## Build

Requirements: Linux Docker Engine with host networking and an OpenCode client compatible with the packaged server, **2.3.0**. The upstream OpenCode base image is pinned by digest. Alpine packages and Python dependencies are installed at build time; Prometheus and Kubernetes native binaries are pinned and checksum-verified for amd64/arm64.

```bash
docker build -t incident-investigator:local build
```

Both model profiles are included. `INVESTIGATOR_MODEL_PROFILE` selects one at startup; omission selects `openai`. Only that profile's provider credentials are needed.

| Profile | Main investigation | General subagent | Title / explore | Credential |
| --- | --- | --- | --- | --- |
| `anthropic` | `claude-fable-5-1` | `claude-sonnet-5-5` | `claude-haiku-5-5` | `ANTHROPIC_API_KEY` |
| `openai` | `gpt-6-luna` | `gpt-6-luna` | `gpt-6-luna` | `OPENAI_API_KEY` |

These are packaged assignments, not evaluated quality recommendations. Profiles select models only; they cannot change tool access or instructions. There is no automatic task router, ensemble, or provider fallback. Each inference uses one model.

Override model assignments in the container's `lab/investigator/.env` using full `provider/model` IDs:

```dotenv
INVESTIGATOR_MODEL=openai/gpt-6-luna
INVESTIGATOR_SMALL_MODEL=openai/gpt-6-luna
INVESTIGATOR_GENERAL_MODEL=openai/gpt-6-luna
INVESTIGATOR_EXPLORE_MODEL=openai/gpt-6-luna
```

These select the main investigator, title generation, general subagent, and exploration subagent respectively. Omitted variables retain the selected profile's defaults; empty values are rejected. Startup validates the IDs and generates configuration under `/tmp/investigator-config/profiles/`, including the provider model catalog and access policies. Only providers packaged in the image are supported, and their API keys must be supplied. Credentials remain environment references in the generated file. Recreate the container after changing these settings; no rebuild is needed.

## Run

First obtain an **investigator-only kubeconfig**, containing an expiring read-only service-account token, the cluster endpoint, and its CA. Do not mount the administrative kubeconfig exported by the lab. See [access preparation](lab/investigator/README.md#prepare) for the lab identity and file handling.

After building the image and provisioning the platform, follow the [access preparation instructions](lab/investigator/README.md#prepare). Preparation initializes persistent directory permissions and creates `lab/investigator/.env` and the investigator-only kubeconfig. Fill in the selected model-provider API key in that file, then start the agent:

```bash
docker run -d --name investigator --init --network host --read-only \
  --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /home/investigator:uid=10001,gid=10001,mode=0700 \
  --mount "type=bind,src=$(pwd)/lab/investigator/state/opencode,dst=/home/investigator/.local" \
  --mount "type=bind,src=$(pwd)/lab/investigator/state/workspace,dst=/workspace" \
  --tmpfs /tmp:mode=1777 \
  --mount "type=bind,src=$(pwd)/lab/investigator/kubeconfig,dst=/tmp/investigator.kubeconfig,readonly" \
  --env-file lab/investigator/.env incident-investigator:local
```

For the OpenAI profile, set `INVESTIGATOR_MODEL_PROFILE=openai` and `OPENAI_API_KEY` in `lab/investigator/.env`. Do not inject unused provider keys, the host access file `lab/.env`, or administrative credentials.

Wait until health is `healthy`, then attach:

```bash
docker inspect --format '{{.State.Health.Status}}' investigator
set -a
source lab/.env
set +a
opencode --server "$OPENCODE_SERVER_URL"
```

Use the host OpenCode 2.3.0 client. `lab/.env` supplies the server URL and `OPENCODE_PASSWORD`; the authentication username is fixed to `opencode`. Do not pass `/workspace` as a positional host path: that argument changes the host client's local directory. The client falls back to the server's default location, `/workspace`, when the host directory is unavailable remotely. Docker health checks authenticated `/api/info`, not models or evidence sources. MCP connections load asynchronously; `check-health.py` waits for their status. No paid startup probes are made.

OpenCode listens only on `127.0.0.1:4096`. Host networking makes the lab's localhost endpoints reachable; it also grants access to other workstation-local services. There are no published Docker ports.

```bash
docker logs investigator
docker rm -f investigator
unset OPENCODE_PASSWORD
```

Sessions and workspace artifacts persist under the gitignored `lab/investigator/state/`. Reuse these mounts when recreating the container; deleting the host directory deletes that history. Rerunning preparation preserves existing contents. Rotate or renew the Kubernetes credential outside the agent when it expires.

## Configuration

- `build/config/opencode.json`: common server/provider settings and the three explicit MCP entries. Credentials use `{env:NAME}` references.
- `build/config/model-profiles.json`: model assignments. The compiler produces complete profile configurations inside the image.
- `build/config/opensearch.yaml` and `build/config/kubernetes.toml`: native tool restrictions; no custom server code.
- `build/instructions/main/` and `tools/`: all UTF-8 text files are merged at build time, main first, then tools, sorting paths lexically within each directory. The image stores the result at `/opt/investigator/instructions/AGENTS.md`; startup copies it to `/workspace/AGENTS.md`.

Users select a packaged model profile and supply credentials, not their own OpenCode configuration. Startup rejects configuration overrides and checks required variables plus kubeconfig readability. There is no installation, connectivity-check, or model-validation framework. Adding tools means explicitly changing this image, its configuration, instructions, and tests.

Default endpoints are `http://localhost:9090` for Prometheus and `https://localhost:9200` for OpenSearch. Kubernetes uses the endpoint in its credential file. The lab catalog uses `http://<kind-node-ip>:30081/catalog.json`; access preparation discovers the address and sets `CATALOG_URL`. Override documented settings with `docker run --env NAME=value`; secrets should use exported variables and `--env NAME` instead. See [packaged tool configuration](build/config/) and the [lab platform guide](lab/platform/README.md).

## Safety

Use least-privilege service accounts. Kubernetes RBAC and OpenSearch roles enforce downstream access; MCP filters are additional guardrails. The image still allows local shell execution, so it is **not a credential-isolation boundary**: the agent can read its injected environment or kubeconfig. Do not expose it as a shared server or mount the Docker socket.

Raw OpenCode/integration process output is suppressed rather than forwarded into container logs. Debug with synthetic credentials. OpenSearch TLS verification defaults to disabled for this lab's demo certificate only; use trusted certificates and verification outside the lab.

## Tests

```bash
python3 -m unittest discover -s build/tests -v
bash build/tests/docker/smoke.sh
```

The Docker smoke test uses `docker run`, isolated test networking, real MCP servers, and fake model/monitoring/Kubernetes APIs. It exercises both profiles, read operations, denied tools, credential canaries, instruction merging, concurrent sessions, and restart with evidence sources unavailable. All model requests use synthetic endpoints; no paid requests are made. Native OpenSearch initialization requires outbound access to its upstream API schemas. These tests do not measure investigation quality or prove credential isolation.

See the [specifications](docs/specs.md), [design](docs/design.md), [tool reference](docs/tools.md), [lab overview](lab/README.md), and [investigator instructions](lab/investigator/README.md). Article drafts are maintained separately; final Markdown articles belong in this repository.
