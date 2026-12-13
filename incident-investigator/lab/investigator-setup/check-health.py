#!/usr/bin/env python3
"""Check OpenCode and MCP connections inside the pod without making model requests."""
import base64
import json
import os
import time
import urllib.request


def main():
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
    result = {
        "opencode_healthy": health.get("version") == "2.3.0" and health.get("pid", 0) > 0,
        "version": health.get("version"),
        "model": config.get("model"),
        "profile": os.environ.get("INVESTIGATOR_MODEL_PROFILE", "openai"),
        "mcp": {entry["name"]: entry["status"].get("status") for entry in statuses},
    }
    print(json.dumps(result, indent=2))
    expected = dict.fromkeys(("kubernetes", "prometheus", "opensearch"), "connected")
    if not result["opencode_healthy"] or result["mcp"] != expected:
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, StopIteration):
        raise SystemExit("OpenCode API check failed; no response bodies or credentials were printed.")
