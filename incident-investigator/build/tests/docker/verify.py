import asyncio
import base64
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, "/opt/investigator/scripts")
from verify_tools import verify


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class API:
    def __init__(self):
        encoded = base64.b64encode(f"opencode:{os.environ['OPENCODE_PASSWORD']}".encode()).decode()
        self.headers = {"Authorization": f"Basic {encoded}", "Content-Type": "application/json"}
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, path, method="GET", payload=None, timeout=10):
        parameters = {}
        if path in ("/api/config", "/api/mcp", "/api/agent", "/api/model", "/api/location"):
            parameters["location[directory]"] = "/workspace"
        elif path == "/api/session" and method == "GET":
            parameters["directory"] = "/workspace"
        query = "?" + urllib.parse.urlencode(parameters) if parameters else ""
        body = None if payload is None else json.dumps(payload).encode()
        request = urllib.request.Request("http://127.0.0.1:4096" + path + query,
                                         data=body, headers=self.headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                result = response.read(4 * 1024 * 1024 + 1)
                if len(result) > 4 * 1024 * 1024:
                    raise RuntimeError("OpenCode response exceeded the size limit")
                return json.loads(result) if result else None
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"OpenCode request failed (HTTP {error.code})") from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            raise RuntimeError("OpenCode request failed or timed out") from None


api = API()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def model_request_count():
    with opener.open(os.environ["CATALOG_URL"].rsplit("/", 1)[0] + "/model-requests", timeout=5) as response:
        return json.load(response)["count"]


def model_reference(value):
    provider, model = value.split("/", 1)
    return {"providerID": provider, "id": model}


require(os.getuid() == 10001 and os.getgid() == 10001, "incorrect runtime user or group")
require(Path.cwd() == Path("/workspace"), "incorrect working directory")
require(api.request("/api/info")["version"] == "2.3.0", "incorrect OpenCode server version")
require("## Source: instructions/main/00-investigation.md" in Path("/workspace/AGENTS.md").read_text(), "missing merged instructions")
require(Path("/workspace/AGENTS.md").read_bytes() == Path("/opt/investigator/instructions/AGENTS.md").read_bytes(), "startup did not install build-time instructions")
deadline = time.monotonic() + 100
while True:
    statuses = api.request("/api/mcp", timeout=90)["data"]
    if ({entry["name"] for entry in statuses} == {"prometheus", "kubernetes", "opensearch"}
            and all(entry["status"]["status"] == "connected" for entry in statuses)):
        break
    require(time.monotonic() < deadline, "MCP connections did not become ready: " +
            str({entry["name"]: entry["status"]["status"] for entry in statuses}))
    time.sleep(1)
require({entry["name"] for entry in statuses} == {"prometheus", "kubernetes", "opensearch"}, "incorrect MCP integrations")
for entry in statuses:
    require(entry["status"]["status"] == "connected", f"disconnected MCP integration: {entry['name']}")
asyncio.run(asyncio.wait_for(verify(), timeout=120))
catalog = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--max-time", "15", os.environ["CATALOG_URL"]],
                         check=True, capture_output=True, text=True)
require(isinstance(json.loads(catalog.stdout)["services"], list), "invalid catalog response")
require(api.request("/api/session")["data"] == [], "startup created unexpected sessions")
require(model_request_count() == 0, "startup made model requests")
documents = api.request("/api/config")
config = next(entry["info"] for entry in documents if entry.get("path", "").startswith("/opt/investigator/config/profiles/"))
packaged = json.loads(Path("/opt/investigator/config/profiles", os.environ["INVESTIGATOR_MODEL_PROFILE"] + ".json").read_text())
profile = os.environ["INVESTIGATOR_MODEL_PROFILE"]
require(set(config["providers"]) == {profile}, "wrong provider selected")
require(config["policies"][-2:] == [{"action": "provider.use", "resource": "*", "effect": "deny"},
                                   {"action": "provider.use", "resource": profile, "effect": "allow"}], "provider policy lost")
models = api.request("/api/model")["data"]
require(models and {model["providerID"] for model in models} == {profile}, "provider policy not enforced")
agents = {entry["id"]: entry for entry in api.request("/api/agent")["data"]}
for name in ("general", "explore", "title"):
    require(agents[name].get("model") == model_reference(packaged["agents"][name]["model"]), "agent model assignment lost")
sessions = []
try:
    for title, agent, model in (("First", "build", packaged["model"]),
                                ("Second", "general", packaged["agents"]["general"]["model"])):
        session = api.request("/api/session", "POST", {"title": title, "agent": agent,
                              "model": model_reference(model), "location": {"directory": "/workspace"}})["data"]
        sessions.append(session)
        require(api.request(f"/api/session/{session['id']}")["data"]["title"] == title, "session metadata mixed")
    require(sessions[0]["id"] != sessions[1]["id"], "session identifiers are not distinct")

    def prompt(session):
        api.request(f"/api/session/{session['id']}/prompt", "POST",
                    {"text": "Reply READY only. Do not use tools."})
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            messages = api.request(f"/api/session/{session['id']}/message")["data"]
            answers = [message for message in messages if message["type"] == "assistant"
                       and message.get("time", {}).get("completed")]
            if answers:
                return answers[-1]
            time.sleep(0.25)
        raise RuntimeError("Synthetic model response timed out")

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(prompt, sessions))
    for result, expected in zip(results, (packaged["model"], packaged["agents"]["general"]["model"])):
        require(not result.get("error"), "concurrent synthetic model request failed: " + str(result.get("error")))
        require({key: result["model"].get(key) for key in ("providerID", "id")} == model_reference(expected),
                "incorrect model selected: " + str(result["model"]) + "; expected " + expected)
        require(any(part.get("text") == "READY" for part in result["content"]), "missing synthetic response")
finally:
    for session in sessions:
        api.request(f"/api/session/{session['id']}", "DELETE")
try:
    opener.open("http://127.0.0.1:4096/api/info", timeout=5)
except urllib.error.HTTPError as error:
    require(error.code == 401, "unexpected unauthenticated response")
else:
    raise RuntimeError("unauthenticated server access was accepted")
print("Docker V2 smoke checks passed")
