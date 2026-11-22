import base64
import json
from pathlib import Path


for path in Path("/opt/investigator/config/profiles").glob("*.json"):
    config = json.loads(path.read_text())
    for settings in config["providers"].values():
        settings["settings"]["baseURL"] = "http://provider:8080/v1"
    path.write_text(json.dumps(config))

Path("/opt/smoke/kubeconfig").write_text(json.dumps({
    "apiVersion": "v1", "kind": "Config",
    "clusters": [{"name": "smoke", "cluster": {"server": "https://provider:8443/kubernetes", "certificate-authority-data": base64.b64encode(Path("/opt/smoke/provider.crt").read_bytes()).decode()}}],
    "users": [{"name": "investigator", "user": {"token": "smoke-kube-canary"}}],
    "contexts": [{"name": "smoke", "context": {"cluster": "smoke", "user": "investigator", "namespace": "application"}}],
    "current-context": "smoke",
}))
