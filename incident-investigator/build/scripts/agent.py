import base64
import json
import os
from pathlib import Path
import re
import shutil
import sys
import urllib.error
import urllib.request

try:
    from .compile_profiles import MODEL_VARIABLES, compile_profiles
except ImportError:
    from compile_profiles import MODEL_VARIABLES, compile_profiles


ROOT = Path("/opt/investigator")
WORKSPACE = Path("/workspace")
ENV_REFERENCE = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


class StartupError(Exception):
    pass


def config_path(root, profile=None):
    try:
        profiles = json.loads((root / "config/model-profiles.json").read_text())
        selected = profiles["default_profile"] if profile is None else profile
        if not isinstance(selected, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", selected):
            raise StartupError("invalid model profile name")
        if selected not in profiles["profiles"]:
            raise StartupError("unknown model profile")
        return root / "config/profiles" / f"{selected}.json"
    except (OSError, ValueError, TypeError, KeyError):
        raise StartupError("cannot read packaged model profiles") from None


def load_config(root, profile=None):
    try:
        config = json.loads(config_path(root, profile).read_text())
    except (OSError, ValueError):
        raise StartupError("cannot read packaged OpenCode configuration") from None
    if not isinstance(config, dict):
        raise StartupError("packaged OpenCode configuration must be an object")
    return config


def required_environment(config):
    required = {"OPENCODE_PASSWORD"}

    def visit(value):
        if isinstance(value, str):
            required.update(ENV_REFERENCE.findall(value))
        elif isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict) and value.get("disabled") is not True:
            for item in value.values():
                visit(item)

    visit(config)
    return required


def prepare_environment(root, config, environment):
    allowed = {"OPENCODE_PASSWORD"}
    forbidden = sorted(name for name in environment if
                       (name.startswith("OPENCODE_") and name not in allowed) or name == "INVESTIGATOR_ENV")
    if forbidden:
        raise StartupError("unsupported runtime settings: " + ", ".join(forbidden))
    missing = sorted(name for name in required_environment(config) if not environment.get(name))
    if missing:
        raise StartupError("missing required environment variables: " + ", ".join(missing))
    return dict(environment, **{
        "OPENCODE_CONFIG": str(config_path(root, environment.get("INVESTIGATOR_MODEL_PROFILE"))),
        "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
        "OPENCODE_DISABLE_CLAUDE_CODE": "1",
        "OPENCODE_DISABLE_MODELS_FETCH": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    })


def install_instructions(root, workspace):
    source = root / "instructions/AGENTS.md"
    if not source.is_file():
        raise StartupError("missing compiled instructions; rebuild the image")
    temporary = workspace / ".AGENTS.md.tmp"
    shutil.copyfile(source, temporary)
    temporary.replace(workspace / "AGENTS.md")


def start(environment, root=ROOT, workspace=WORKSPACE):
    os.umask(0o077)
    config = load_config(root, environment.get("INVESTIGATOR_MODEL_PROFILE"))
    runtime_path = None
    if any(name in environment for name in MODEL_VARIABLES):
        destination = Path("/tmp/investigator-config/profiles")
        try:
            compile_profiles(root / "config", environment, destination)
        except (OSError, ValueError, TypeError, KeyError):
            raise StartupError("invalid model settings; use provider/model IDs from configured providers") from None
        runtime_path = destination / config_path(root, environment.get("INVESTIGATOR_MODEL_PROFILE")).name
        config = json.loads(runtime_path.read_text())
    prepared = prepare_environment(root, config, environment)
    if runtime_path is not None:
        prepared["OPENCODE_CONFIG"] = str(runtime_path)
    kubeconfig = prepared.get("KUBECONFIG")
    if kubeconfig and (not Path(kubeconfig).is_file() or not os.access(kubeconfig, os.R_OK)):
        raise StartupError("provide a readable KUBECONFIG credential file")
    listen_host = prepared.get("INVESTIGATOR_LISTEN_HOST", "127.0.0.1")
    workspace.mkdir(parents=True, exist_ok=True)
    install_instructions(root, workspace)
    os.chdir(workspace)
    print("investigator: starting OpenCode", flush=True)
    with open(os.devnull, "w") as output:
        os.dup2(output.fileno(), 1)
        os.dup2(output.fileno(), 2)
    os.execvpe("opencode", ["opencode", "serve", "--hostname", listen_host, "--port", "4096"], prepared)


def healthcheck():
    try:
        encoded = base64.b64encode(f"opencode:{os.environ['OPENCODE_PASSWORD']}".encode()).decode()
        request = urllib.request.Request("http://127.0.0.1:4096/api/info",
                                         headers={"Authorization": f"Basic {encoded}"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=2) as response:
            result = json.loads(response.read(4096))
        return 0 if isinstance(result, dict) and result.get("version") == "2.3.0" and result.get("pid", 0) > 0 else 1
    except (KeyError, OSError, ValueError, urllib.error.URLError):
        return 1


def main():
    if sys.argv[1:] == ["health"]:
        return healthcheck()
    if sys.argv[1:]:
        print("usage: agent.py [health]", file=sys.stderr)
        return 1
    try:
        start(dict(os.environ))
    except StartupError as error:
        print(f"investigator: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError):
        print("investigator: cannot prepare or start OpenCode", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
