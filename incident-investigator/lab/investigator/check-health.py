#!/usr/bin/env python3
"""Check Docker/OpenCode health and MCP connections without making model requests."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys


API_CHECK = '''
import base64, json, os, time, urllib.request
try:
    encoded = base64.b64encode(f"opencode:{os.environ['OPENCODE_PASSWORD']}".encode()).decode()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(path, timeout=5):
        query = urllib.request.Request("http://127.0.0.1:4096" + path + "?location%5Bdirectory%5D=/workspace",
                                       headers={"Authorization": "Basic " + encoded})
        with opener.open(query, timeout=timeout) as response:
            return json.load(response)
    health = request("/api/info")
    documents = request("/api/config")
    config = next(entry["info"] for entry in documents if entry.get("type") == "document"
                  and entry.get("path", "").startswith(("/opt/investigator/config/profiles/",
                                                        "/tmp/investigator-config/profiles/")))
    deadline = time.monotonic() + 95
    while True:
        statuses = request("/api/mcp", timeout=10)["data"]
        if ({entry["name"] for entry in statuses} == {"prometheus", "kubernetes", "opensearch"}
                and all(entry["status"]["status"] != "pending" for entry in statuses)):
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(1)
    print(json.dumps({"opencode_healthy": health.get("version") == "2.3.0" and health.get("pid", 0) > 0,
                      "version": health.get("version"), "model": config.get("model"),
                      "profile": os.environ.get("INVESTIGATOR_MODEL_PROFILE", "openai"),
                      "mcp": {entry["name"]: entry["status"].get("status") for entry in statuses}}))
except (OSError, ValueError, KeyError, StopIteration):
    raise SystemExit("OpenCode API check failed; no response bodies or credentials were printed.")
'''


def docker(*arguments, **settings):
    return subprocess.run(["docker", *arguments], capture_output=True, text=True,
                          check=True, timeout=110, **settings).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("container", nargs="?", default="investigator", help="container name (default: investigator)")
    arguments = parser.parse_args()
    try:
        container = json.loads(docker("inspect", "--", arguments.container))[0]
        environment = dict(entry.split("=", 1) for entry in container["Config"].get("Env", []))
        sensitive = [value for name, value in environment.items()
                     if any(word in name for word in ("PASSWORD", "KEY", "TOKEN", "SECRET")) and value]
        password = environment.get("OPENCODE_PASSWORD", "")
        sensitive.append(base64.b64encode(
            f"opencode:{password}".encode()).decode())
        kubeconfig = Path(__file__).resolve().parent / "kubeconfig"
        if kubeconfig.is_file():
            try:
                sensitive.extend(user.get("user", {}).get("token", "")
                                 for user in json.loads(kubeconfig.read_text()).get("users", []))
            except ValueError:
                pass
        state = container["State"]
        health = state.get("Health", {})
        print(json.dumps({"container": arguments.container, "state": state["Status"],
                          "exit_code": state["ExitCode"], "health": health.get("Status", "not configured"),
                          "failing_streak": health.get("FailingStreak"),
                          "recent_health_checks": [{"finished": entry.get("End"), "exit_code": entry["ExitCode"]}
                                                   for entry in health.get("Log", [])]}, indent=2))
        logs = subprocess.run(["docker", "logs", "--tail", "40", arguments.container],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=10, check=True).stdout
        for value in sorted(set(filter(None, sensitive)), key=len, reverse=True):
            logs = logs.replace(value, "[redacted]")
        print("Recent logs (known credentials redacted):\n" + logs.rstrip())
        if not state["Running"]:
            return 1
        result = json.loads(docker("exec", "-i", arguments.container, "python3", "-", input=API_CHECK))
        print(json.dumps(result, indent=2))
        print("No model requests made. MCP connections do not verify downstream reads or model API access.")
        integrations = result["mcp"]
        return 0 if (health.get("Status") == "healthy" and result["opencode_healthy"]
                     and set(integrations) == {"prometheus", "kubernetes", "opensearch"}
                     and all(status == "connected" for status in integrations.values())) else 1
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        print("Health check failed. Check the container name, Docker permissions, and OpenCode availability.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
