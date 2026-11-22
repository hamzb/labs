import copy
import json
from pathlib import Path
import re
import sys


MODEL_VARIABLES = {
    "INVESTIGATOR_MODEL": "model",
    "INVESTIGATOR_SMALL_MODEL": "small_model",
    "INVESTIGATOR_GENERAL_MODEL": "general",
    "INVESTIGATOR_EXPLORE_MODEL": "explore",
}


def compile_profiles(directory, environment=None, destination=None):
    base = json.loads((directory / "opencode.json").read_text())
    runtime = json.loads((directory / "model-profiles.json").read_text())
    if not isinstance(base, dict) or not isinstance(runtime, dict):
        raise ValueError("configuration must be an object")
    profiles = runtime.get("profiles")
    if not isinstance(profiles, dict) or not profiles or runtime.get("default_profile") not in profiles:
        raise ValueError("model-profiles.json must declare profiles and a valid default_profile")
    if environment is not None:
        selected = environment.get("INVESTIGATOR_MODEL_PROFILE", runtime["default_profile"])
        if selected not in profiles:
            raise ValueError("unknown model profile")
        for variable, field in MODEL_VARIABLES.items():
            if variable in environment:
                target = profiles[selected] if field in {"model", "small_model"} else profiles[selected]["agent_models"]
                target[field] = environment[variable]
    compiled = {}
    for name, profile in profiles.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
            raise ValueError("invalid model profile name")
        if not isinstance(profile, dict) or set(profile) != {"model", "small_model", "agent_models"}:
            raise ValueError("profiles must contain only model, small_model, and agent_models")
        if not isinstance(profile["agent_models"], dict):
            raise ValueError("agent_models must be an object")
        config = copy.deepcopy(base)
        config["model"] = profile["model"]
        config.setdefault("agents", {}).setdefault("title", {})["model"] = profile["small_model"]
        for agent, model in profile["agent_models"].items():
            if agent not in {"general", "explore"}:
                raise ValueError("agent_models supports only the general and explore subagents")
            config.setdefault("agents", {}).setdefault(agent, {})["model"] = model
        if any("model" in settings for settings in base.get("agents", {}).values()):
            raise ValueError("agent model assignments belong in model-profiles.json")
        models = [profile["model"], profile["small_model"], *profile["agent_models"].values()]
        if not all(isinstance(model, str) and re.fullmatch(r"[a-z0-9_-]+/[^\s{}]+", model) for model in models):
            raise ValueError("models must use provider/model format")
        providers = {}
        for model in sorted(set(models)):
            provider, model_id = model.split("/", 1)
            if provider not in base.get("providers", {}):
                raise ValueError("profile references an unconfigured provider")
            if provider not in providers:
                providers[provider] = copy.deepcopy(base["providers"][provider])
                providers[provider]["models"] = {}
            providers[provider]["models"][model_id] = {}
        config["providers"] = providers
        config["policies"] = [*base.get("policies", []),
                              {"action": "provider.use", "resource": "*", "effect": "deny"},
                              *({"action": "provider.use", "resource": provider, "effect": "allow"}
                                for provider in sorted(providers))]
        compiled[name] = config
    destination = directory / "profiles" if destination is None else destination
    destination.mkdir(parents=True, exist_ok=True)
    for name, config in compiled.items():
        (destination / f"{name}.json").write_text(json.dumps(config, indent=2) + "\n")


if __name__ == "__main__":
    try:
        compile_profiles(Path(sys.argv[1]))
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        sys.exit("invalid packaged model profiles or OpenCode configuration")

