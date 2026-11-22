import copy
import json
from pathlib import Path
import tempfile
import unittest

from build.scripts import agent
from build.scripts.compile_profiles import compile_profiles


TOOL_ENVIRONMENT = {
    "PROMETHEUS_URL": "http://localhost:9090", "KUBECONFIG": "/tmp/investigator.kubeconfig",
    "OPENSEARCH_URL": "https://localhost:9200", "OPENSEARCH_LOG_READER_USERNAME": "reader",
    "OPENSEARCH_LOG_READER_PASSWORD": "test-reader-secret", "OPENSEARCH_SSL_VERIFY": "false",
}


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.directory = self.root / "config"
        self.directory.mkdir()
        source = Path(__file__).resolve().parents[1] / "config"
        self.base = json.loads((source / "opencode.json").read_text())
        self.runtime = json.loads((source / "model-profiles.json").read_text())
        self.write()

    def write(self):
        (self.directory / "opencode.json").write_text(json.dumps(self.base))
        (self.directory / "model-profiles.json").write_text(json.dumps(self.runtime))

    def test_each_profile_keeps_tools_and_uses_only_selected_provider(self):
        original = copy.deepcopy(self.base)
        compile_profiles(self.directory)
        for profile, settings in self.runtime["profiles"].items():
            config = agent.load_config(self.root, profile)
            self.assertEqual(config["mcp"], original["mcp"])
            self.assertEqual(config["permissions"], original["permissions"])
            self.assertEqual(config["instructions"], original["instructions"])
            self.assertEqual(config["model"], settings["model"])
            self.assertEqual(config["agents"]["title"]["model"], settings["small_model"])
            self.assertEqual(config["policies"], [{"action": "provider.use", "resource": "*", "effect": "deny"},
                                                  {"action": "provider.use", "resource": profile, "effect": "allow"}])
            self.assertEqual(set(config["providers"]), {profile})
            expected_models = {settings["model"], settings["small_model"], *settings["agent_models"].values()}
            self.assertEqual(len(config["providers"][profile]["models"]), len(expected_models))
            self.assertEqual(config["agents"]["general"]["model"], settings["agent_models"]["general"])
        self.assertEqual(json.loads((self.directory / "opencode.json").read_text()), original)

    def test_default_and_explicit_selection(self):
        compile_profiles(self.directory)
        self.assertEqual(agent.config_path(self.root).name, "openai.json")
        self.assertEqual(agent.config_path(self.root, "anthropic").name, "anthropic.json")

    def test_runtime_models_update_assignments_and_provider_catalog(self):
        destination = self.root / "runtime/profiles"
        environment = {"INVESTIGATOR_MODEL_PROFILE": "openai",
                       "INVESTIGATOR_MODEL": "openai/gpt-6.1-sol",
                       "INVESTIGATOR_SMALL_MODEL": "openai/gpt-6-luna",
                       "INVESTIGATOR_GENERAL_MODEL": "openai/gpt-6.1-sol",
                       "INVESTIGATOR_EXPLORE_MODEL": "openai/gpt-6-luna"}
        compile_profiles(self.directory, environment, destination)
        config = json.loads((destination / "openai.json").read_text())
        self.assertEqual(config["model"], environment["INVESTIGATOR_MODEL"])
        self.assertEqual(config["agents"]["general"]["model"], environment["INVESTIGATOR_GENERAL_MODEL"])
        self.assertEqual(config["agents"]["title"]["model"], environment["INVESTIGATOR_SMALL_MODEL"])
        self.assertEqual(config["agents"]["explore"]["model"], environment["INVESTIGATOR_EXPLORE_MODEL"])
        self.assertEqual(set(config["providers"]["openai"]["models"]), {"gpt-6.1-sol", "gpt-6-luna"})
        self.assertEqual(config["mcp"], self.base["mcp"])
        self.assertEqual(config["permissions"], self.base["permissions"])
        self.assertEqual(json.loads((self.directory / "model-profiles.json").read_text()), self.runtime)

    def test_invalid_runtime_models_are_rejected(self):
        for model in ("", "no-provider", "unknown/model", "{env:OTHER_MODEL}"):
            with self.subTest(model=model), self.assertRaises(ValueError):
                compile_profiles(self.directory, {"INVESTIGATOR_MODEL": model}, self.root / "runtime")

    def test_invalid_selection_cannot_read_arbitrary_paths(self):
        for name in ("", "unknown", "../../opencode", "/tmp/config"):
            with self.subTest(name=name), self.assertRaises(agent.StartupError):
                agent.load_config(self.root, name)

    def test_only_selected_credentials_are_required(self):
        compile_profiles(self.directory)
        for name, key in (("anthropic", "ANTHROPIC_API_KEY"), ("openai", "OPENAI_API_KEY")):
            config = agent.load_config(self.root, name)
            self.assertEqual(agent.required_environment(config), {key, "OPENCODE_PASSWORD"} | set(TOOL_ENVIRONMENT))
            environment = dict(TOOL_ENVIRONMENT, **{key: "canary", "OPENCODE_PASSWORD": "password", "INVESTIGATOR_MODEL_PROFILE": name})
            prepared = agent.prepare_environment(self.root, config, environment)
            self.assertEqual(prepared["OPENCODE_CONFIG"], str(self.directory / "profiles" / f"{name}.json"))
            del environment[key]
            with self.assertRaisesRegex(agent.StartupError, key):
                agent.prepare_environment(self.root, config, environment)

    def test_profile_cannot_change_tools_or_permissions(self):
        for field in ("mcp", "permissions", "policies", "instructions"):
            with self.subTest(field=field):
                self.runtime["profiles"]["anthropic"][field] = {}
                self.write()
                with self.assertRaisesRegex(ValueError, "only model"):
                    compile_profiles(self.directory)
                del self.runtime["profiles"]["anthropic"][field]

    def test_invalid_definitions_fail_build(self):
        for value in (None, "bad", "missing/model", "{env:MODEL}"):
            with self.subTest(value=value):
                self.runtime["profiles"]["anthropic"]["model"] = value
                self.write()
                with self.assertRaises(ValueError):
                    compile_profiles(self.directory)

    def test_invalid_default_fails_build(self):
        self.runtime["default_profile"] = "missing"
        self.write()
        with self.assertRaisesRegex(ValueError, "default_profile"):
            compile_profiles(self.directory)

    def test_one_profile_can_reference_multiple_providers(self):
        self.runtime["profiles"]["anthropic"]["agent_models"]["general"] = "openai/gpt-6.1-sol"
        self.write()
        compile_profiles(self.directory)
        config = agent.load_config(self.root, "anthropic")
        self.assertEqual([rule["resource"] for rule in config["policies"] if rule["effect"] == "allow"], ["anthropic", "openai"])
        self.assertEqual(agent.required_environment(config), {
            "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "OPENCODE_PASSWORD",
        } | set(TOOL_ENVIRONMENT))
