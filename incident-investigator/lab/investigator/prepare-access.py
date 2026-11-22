#!/usr/bin/env python3
"""Prepare persistent directories and export read-only investigator access."""
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import shlex
import ssl
import subprocess
import sys
import urllib.error
import urllib.request


def read_environment(path, shell_quoted=False):
    values = dict(line.removeprefix("export ").split("=", 1) for line in path.read_text().splitlines()
                  if line.strip() and not line.lstrip().startswith("#"))
    return {name: "".join(shlex.split(value)) for name, value in values.items()} if shell_quoted else values


DIRECTORY = Path(__file__).resolve().parent
LAB = DIRECTORY.parent
ADMIN_CONFIG = LAB / ".state/kubeconfig"
KUBECTL = str(LAB / ".state/bin/kubectl") if (LAB / ".state/bin/kubectl").is_file() else "kubectl"
SETUP_ENV = LAB / "platform/setup/.env"
CLUSTER = read_environment(SETUP_ENV).get("LAB_CLUSTER", "investigation-lab") if SETUP_ENV.exists() else "investigation-lab"
CONTEXT = "kind-" + CLUSTER


def kubectl(*arguments, credential=ADMIN_CONFIG):
    result = subprocess.run(
        [KUBECTL, "--kubeconfig", str(credential), "--context", CONTEXT, *arguments],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def prepare_state(directory):
    image = "incident-investigator:local"
    subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=True, timeout=15)
    state = directory / "state"
    state.mkdir(mode=0o700, exist_ok=True)
    subprocess.run([
        "docker", "run", "--rm", "--network", "none", "--read-only", "--user", "0", "--entrypoint", "sh",
        "--mount", f"type=bind,src={state.resolve()},dst=/state", image, "-c",
        "mkdir -p /state/opencode /state/workspace && "
        "chown 10001:10001 /state/opencode /state/workspace && "
        "chmod 700 /state/opencode /state/workspace",
    ], capture_output=True, check=True, timeout=30)


def main():
    if not ADMIN_CONFIG.is_file():
        sys.exit("Create the platform before preparing investigator access.")
    os.umask(0o077)
    DIRECTORY.chmod(0o700)
    pending_config = DIRECTORY / "kubeconfig.pending"
    pending_environment = DIRECTORY / ".env.pending"
    pending_access = LAB / ".env.pending"
    try:
        prepare_state(DIRECTORY)
        kubectl("apply", "-f", str(LAB / "platform/components/40-investigator-access/manifests.yaml"))
        cluster = json.loads(kubectl("config", "view", "--raw", "--minify", "-o", "json"))["clusters"][0]["cluster"]
        token = kubectl("-n", "application", "create", "token", "investigator", "--duration=1440h")
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        expiry = datetime.fromtimestamp(claims["exp"], timezone.utc).isoformat()
        config = {
            "apiVersion": "v1", "kind": "Config",
            "clusters": [{"name": CLUSTER, "cluster": {
                "server": cluster["server"], "certificate-authority-data": cluster["certificate-authority-data"],
            }}],
            "users": [{"name": "investigator", "user": {"token": token}}],
            "contexts": [{"name": CONTEXT, "context": {
                "cluster": CLUSTER, "user": "investigator", "namespace": "application",
            }}],
            "current-context": CONTEXT,
        }
        pending_config.write_text(json.dumps(config, indent=2) + "\n")
        kubectl("-n", "application", "get", "pods", "-o", "name", credential=pending_config)
        for action in (("get", "secrets"), ("delete", "pods"), ("create", "pods/exec")):
            result = subprocess.run(
                [KUBECTL, "--kubeconfig", str(pending_config), "auth", "can-i", *action, "-n", "monitoring"],
                capture_output=True, text=True,
            )
            if result.returncode != 1 or result.stdout.strip() != "no":
                raise ValueError("Kubernetes permission check failed")
        password = base64.b64decode(json.loads(kubectl(
            "-n", "monitoring", "get", "secret", "opensearch-log-reader", "-o", "json",
        ))["data"]["password"]).decode()
        environment = read_environment(DIRECTORY / ".env.example")
        if (DIRECTORY / ".env").exists():
            environment.update(read_environment(DIRECTORY / ".env"))
        legacy_password = environment.pop("OPENCODE_SERVER_PASSWORD", None)
        environment.pop("OPENCODE_SERVER_USERNAME", None)
        if not environment.get("OPENCODE_PASSWORD") and legacy_password:
            environment["OPENCODE_PASSWORD"] = legacy_password
        environment.pop("KUBERNETES_TOKEN_EXPIRES_AT", None)
        nodes = json.loads(kubectl("get", "nodes", "-o", "json"))
        node_ip = next(address["address"] for address in nodes["items"][0]["status"]["addresses"]
                       if address["type"] == "InternalIP")
        catalog = json.loads(kubectl("-n", "catalog", "get", "service", "catalog", "-o", "json"))
        catalog_port = next(port["nodePort"] for port in catalog["spec"]["ports"] if port["name"] == "http")
        for profile, variable in (("anthropic", "ANTHROPIC_API_KEY"), ("openai", "OPENAI_API_KEY")):
            if environment.get("INVESTIGATOR_MODEL_PROFILE") != profile:
                environment.pop(variable, None)
        environment.update({
            "PROMETHEUS_URL": "http://localhost:9090",
            "OPENSEARCH_URL": "https://localhost:9200",
            "OPENSEARCH_LOG_READER_USERNAME": "lab_log_reader",
            "OPENSEARCH_LOG_READER_PASSWORD": password,
            "OPENSEARCH_SSL_VERIFY": "false",
            "KUBECONFIG": "/tmp/investigator.kubeconfig",
            "CATALOG_URL": f"http://{node_ip}:{catalog_port}/catalog.json",
        })
        if not environment.get("OPENCODE_PASSWORD"):
            environment["OPENCODE_PASSWORD"] = secrets.token_hex(32)
        authorization = base64.b64encode(f"lab_log_reader:{password}".encode()).decode()
        request = urllib.request.Request(
            environment["OPENSEARCH_URL"] + "/lab-logs-*/_search?size=0",
            headers={"Authorization": "Basic " + authorization},
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl._create_unverified_context()),
        )
        with opener.open(request, timeout=15) as response:
            if "hits" not in json.load(response):
                raise ValueError("OpenSearch read check failed")
        denied_request = urllib.request.Request(
            environment["OPENSEARCH_URL"] + "/lab-logs-*/_delete_by_query",
            data=b'{"query":{"match_none":{}}}', method="POST",
            headers={"Authorization": "Basic " + authorization, "Content-Type": "application/json"},
        )
        try:
            with opener.open(denied_request, timeout=15):
                raise ValueError("OpenSearch write permission must be denied")
        except urllib.error.HTTPError as error:
            if error.code != 403:
                raise ValueError("OpenSearch write permission check failed") from None
        pending_environment.write_text("".join(f"{name}={value}\n" for name, value in environment.items()))
        access = read_environment(LAB / ".env", shell_quoted=True) if (LAB / ".env").exists() else {}
        access.pop("OPENCODE_SERVER_PASSWORD", None)
        access.pop("OPENCODE_SERVER_USERNAME", None)
        access.update({
            "OPENCODE_SERVER_URL": "http://127.0.0.1:4096",
            "OPENCODE_PASSWORD": environment["OPENCODE_PASSWORD"],
            "KUBERNETES_TOKEN_EXPIRES_AT": expiry,
        })
        pending_access.write_text("".join(f"export {name}={shlex.quote(value)}\n" for name, value in access.items()))
        pending_access.chmod(0o600)
        pending_environment.chmod(0o600)
        pending_config.chmod(0o644)
        pending_config.replace(DIRECTORY / "kubeconfig")
        pending_environment.replace(DIRECTORY / ".env")
        pending_access.replace(LAB / ".env")
        print("Prepared .env and investigator-only kubeconfig; Kubernetes and OpenSearch reads passed.")
        print("Kubernetes Secrets, pod deletion, and exec permissions are denied.")
        print("OpenSearch write access is denied.")
        print(f"Kubernetes token expires at {expiry}; rerun this script to renew it.")
        print("Supply your model-provider API key in .env before starting the investigator.")
        print("Host connection settings and token expiry saved to lab/.env.")
        print("Persistent state/workspace directories initialized; existing contents preserved.")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        sys.exit("Preparation failed. Build incident-investigator:local first and check Docker, platform readiness, and permissions; credentials were not printed.")
    finally:
        pending_config.unlink(missing_ok=True)
        pending_environment.unlink(missing_ok=True)
        pending_access.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
