# Run the Investigator Against the Lab

Use this directory for manual investigator runs and future article examples. Run the commands below from the repository root. The platform lab must already be running; the investigator runs outside Kubernetes using Linux Docker host networking.

## Files

| File | Purpose | Tracked |
| --- | --- | --- |
| `.env.example` | Runtime variable template without credentials | Yes |
| `prepare-access.py` | Initialize persistent directories and export read-only credentials | Yes |
| `check-health.py` | Inspect container health, logs, active model, and MCP connections | Yes |
| `.env` | Container inputs and credentials, passed through Docker `--env-file` | No |
| `kubeconfig` | Dedicated read-only Kubernetes identity, endpoint, and CA | No |
| `fault_test_scenarios/` | Scenario guide and operator fault-injection scripts | Yes |
| `fault_test_results/` | Private session exports and fault-test evidence | No |
| `state/` | Persistent OpenCode sessions, local state, and workspace | No |
| `backups/` | Private state backups made before upgrades | No |

Credentials persist on disk in this directory by choice. Ignore rules exclude them from Git; they do not encrypt or erase files. Results may also contain sensitive incident data. Do not force-add ignored files.

## Prepare

After provisioning the platform, build the image and prepare access:

```bash
docker build -t incident-investigator:local build
make -C lab/platform env
python3 lab/investigator/prepare-access.py
```

Preparation uses the built image in a short-lived root container to create `state/opencode/` and `state/workspace/` with ownership UID/GID 10001 and mode 700. Existing contents are preserved. This setup container has no network access, receives no credentials, and exits automatically; the investigator itself continues to run as a non-root user.

It then applies the [read-only Kubernetes RBAC](../platform/components/40-investigator-access/manifests.yaml), requests an investigator service-account token with a requested 60-day lifetime, and writes an investigator-only kubeconfig. It exports the `lab_log_reader` credentials created by the OpenSearch installer and generates an OpenCode server password. It checks authenticated reads and denied write/Secret/exec permissions before publishing the files. No credential values are printed.

The directory uses mode 700, `.env` uses mode 600, and the kubeconfig uses mode 644 for container access. Existing `.env` settings, including provider keys and the OpenCode password, are retained; platform credentials and endpoints are refreshed. Rerun after rebuilding the platform or when the Kubernetes token expires. The actual expiry is recorded as `KUBERNETES_TOKEN_EXPIRES_AT` in the host access file `lab/.env`, alongside the OpenCode URL and login. These host-only settings are excluded from the container input file. Python 3 is required for this preparation step.

Recreate the investigator container after refreshing credentials so it receives the updated environment and kubeconfig mount.

Fill in the selected provider API key in `.env`. The example defaults to OpenAI and Luna. Set `INVESTIGATOR_MODEL`, `INVESTIGATOR_SMALL_MODEL`, `INVESTIGATOR_GENERAL_MODEL`, and `INVESTIGATOR_EXPLORE_MODEL` to full `provider/model` IDs to select the investigator, title, general, and exploration models. Omitted settings use the selected profile's defaults. Recreate the container after editing these values; rebuilding is unnecessary. When changing providers, update both the model IDs and API key. The lab administrator kubeconfig and the platform's full environment export must stay outside the investigator container.

The kubeconfig is readable by container UID 10001 through the file mount; the private parent directory restricts access by other host users. Mount only the file. Its host path is `lab/investigator/kubeconfig`; the `KUBECONFIG` variable in `.env` identifies its container path, `/tmp/investigator.kubeconfig`.

Use unquoted `NAME=value` entries in `.env`, as expected by Docker's `--env-file`; do not source this file into a shell. Defaults target the lab's localhost endpoints. OpenSearch TLS verification is disabled only for the lab's demo certificate. Access preparation sets `CATALOG_URL` to the deployed catalog's NodePort URL on the kind node IP. This address is reachable through the investigator's host network; regenerate access after recreating the kind cluster.

## Run

```bash
docker run -d --name investigator --init --network host --read-only \
  --cap-drop ALL --security-opt no-new-privileges \
  --tmpfs /home/investigator:uid=10001,gid=10001,mode=0700 \
  --mount "type=bind,src=$(pwd)/lab/investigator/state/opencode,dst=/home/investigator/.local" \
  --mount "type=bind,src=$(pwd)/lab/investigator/state/workspace,dst=/workspace" \
  --tmpfs /tmp:mode=1777 \
  --env-file lab/investigator/.env \
  --mount "type=bind,src=$(pwd)/lab/investigator/kubeconfig,dst=/tmp/investigator.kubeconfig,readonly" \
  incident-investigator:local

docker inspect --format '{{.State.Health.Status}}' investigator
```

Wait for `healthy`. This confirms OpenCode availability only. Native OpenSearch MCP initialization requires outbound access to GitHub for API schemas.

Reuse these same host directories whenever recreating the investigator. Rerunning preparation preserves their contents and repairs directory ownership and permissions. `state/opencode/share/opencode/opencode.db` holds the session database; mounting all of `.local` also retains OpenCode's associated data and local state. `state/workspace` retains investigation files. Home configuration/cache and `/tmp` remain temporary, while the prebuilt instructions are copied into the workspace at startup.

The state directory is gitignored and may contain sensitive session content. Use one investigator container at a time with these directories. Back up the state with the investigator stopped; copying a live SQLite database alone can miss pending transactions.

Connect using the host-installed OpenCode 2.3.0 client:

```bash
source lab/.env
opencode --server "$OPENCODE_SERVER_URL"
```

The client uses `OPENCODE_PASSWORD` from the host access file. The Basic-auth username is fixed to `opencode`. The V1 `attach` command and `--dir` option are replaced by `--server`; omit a positional `/workspace`, since that would change the host's local directory. If the host launch directory is absent on the server, the terminal client resolves the server's default location, `/workspace`.

For a terminal client inside the container instead:

```bash
docker exec -it investigator opencode --server http://127.0.0.1:4096
```

Use matching OpenCode 2.3.0 client and server versions.

Follow the [manual test scenarios](fault_test_scenarios/README.md) to establish the order-processing application baseline and execute three controlled fault investigations. Record the prompt, evidence, conclusion, and any failures under `fault_test_results/`. Automated harness tests remain under `build/tests/`.

## Check Container Health

```bash
python3 lab/investigator/check-health.py
```

An optional positional argument selects a different container name. The script reports Docker state and recent health-check results, recent logs with known credentials redacted, authenticated OpenCode health, the active model/provider, and the three MCP connection statuses. It uses credentials already inside the container, without sourcing `.env` or making model requests.

Exit code 0 means Docker reports healthy, OpenCode responds as healthy, and all three MCP servers report connected. Exit code 1 indicates a failed check, a container still starting, or an inspection error. Rerun once startup completes. Connected MCP servers do not establish downstream API permissions or successful model access; test those separately during investigations.

## Stop

```bash
docker rm -f investigator
unset OPENCODE_PASSWORD
```

Removing the container preserves sessions and workspace in `state/`. Recreate it using the same mounts to resume investigations. Deleting `state/` deletes that history. Local credential files also remain; renew the Kubernetes token when it expires and remove credentials when finished.
