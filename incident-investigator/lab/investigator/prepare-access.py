#!/usr/bin/env python3
"""Install model and read-only log credentials into the agent namespace."""
import argparse
import base64
import json
from pathlib import Path
import secrets
import subprocess
import sys


class SettingsError(Exception):
    pass


def read_settings(path):
    values = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            key, separator, value = line.partition("=")
            if not separator:
                raise SettingsError("Expected NAME=value in the runtime environment file.")
            values[key] = value
    profile = values.get("INVESTIGATOR_MODEL_PROFILE", "openai")
    provider_keys = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}
    if profile not in provider_keys:
        raise SettingsError("Unknown investigator model profile.")
    key = provider_keys[profile]
    if not values.get(key):
        raise SettingsError(f"Set {key} in the runtime environment file before deployment.")
    allowed = {key, "OPENCODE_PASSWORD", "INVESTIGATOR_MODEL_PROFILE", "INVESTIGATOR_MODEL",
               "INVESTIGATOR_SMALL_MODEL", "INVESTIGATOR_GENERAL_MODEL", "INVESTIGATOR_EXPLORE_MODEL"}
    return {key: value for key, value in values.items() if key in allowed and value}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    args = parser.parse_args()
    settings = read_settings(args.env_file)
    command = ["kubectl", "--context", args.context]
    reader = subprocess.check_output(command + ["-n", "monitoring", "get", "secret", "opensearch-log-reader",
                                               "-o", "jsonpath={.data.password}"])
    if not reader:
        raise SettingsError("OpenSearch log reader credential is empty.")
    settings["OPENSEARCH_LOG_READER_PASSWORD"] = base64.b64decode(reader, validate=True).decode()
    if "OPENCODE_PASSWORD" not in settings:
        existing = subprocess.check_output(command + ["-n", "application", "get", "secret", "investigator-runtime",
                                                     "--ignore-not-found", "-o", "jsonpath={.data.OPENCODE_PASSWORD}"])
        settings["OPENCODE_PASSWORD"] = base64.b64decode(existing).decode() if existing else secrets.token_hex(32)
    secret = {"apiVersion": "v1", "kind": "Secret", "type": "Opaque",
              "metadata": {"name": "investigator-runtime", "namespace": "application"},
              "data": {key: base64.b64encode(value.encode()).decode() for key, value in settings.items()}}
    # Send credentials on stdin. Server-side apply avoids a last-applied copy in annotations.
    result = subprocess.run(command + ["apply", "--server-side", "--field-manager=investigator-setup", "-f", "-"],
                            input=json.dumps(secret), text=True, capture_output=True)
    if result.returncode:
        raise SettingsError("Could not apply the investigator runtime Secret.")


if __name__ == "__main__":
    try:
        main()
    except SettingsError as error:
        sys.exit(str(error))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        sys.exit("Failed to prepare investigator credentials.")
