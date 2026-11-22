import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

from build.scripts import agent
from build.scripts.compile_instructions import compile_instructions


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.config = {
            "model": "example/model",
            "providers": {"example": {"settings": {"apiKey": "{env:MODEL_API_KEY}"}}}, "mcp": {},
        }
        self.write("config/model-profiles.json", json.dumps({"default_profile": "example", "profiles": {"example": {}}}))
        self.write("config/profiles/example.json", json.dumps(self.config))
        self.environment = {"PATH": os.environ["PATH"], "MODEL_API_KEY": "secret-canary", "OPENCODE_PASSWORD": "password"}

    def write(self, relative, content):
        destination = self.root / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content)
        return destination

    def test_disabled_integrations_do_not_require_credentials(self):
        self.config["mcp"] = {
            "active": {"environment": {"TOKEN": "{env:ACTIVE_TOKEN}"}},
            "disabled": {"disabled": True, "environment": {"TOKEN": "{env:UNUSED_TOKEN}"}},
        }
        self.assertEqual(agent.required_environment(self.config), {"MODEL_API_KEY", "OPENCODE_PASSWORD", "ACTIVE_TOKEN"})

    def test_missing_credentials_report_names_not_values(self):
        with self.assertRaisesRegex(agent.StartupError, "MODEL_API_KEY") as failure:
            agent.prepare_environment(self.root, self.config, dict(self.environment, MODEL_API_KEY=""))
        self.assertNotIn("secret-canary", str(failure.exception))

    def test_runtime_config_overrides_are_rejected(self):
        for name in ("OPENCODE_CONFIG", "OPENCODE_CONFIG_CONTENT", "OPENCODE_PERMISSION", "INVESTIGATOR_ENV"):
            with self.subTest(name=name), self.assertRaises(agent.StartupError):
                agent.prepare_environment(self.root, self.config, dict(self.environment, **{name: "override"}))

    def test_environment_is_prepared_without_mutating_input(self):
        prepared = agent.prepare_environment(self.root, self.config, self.environment)
        self.assertEqual(prepared["OPENCODE_CONFIG"], str(self.root / "config/profiles/example.json"))
        self.assertEqual(prepared["OPENCODE_DISABLE_PROJECT_CONFIG"], "1")
        self.assertNotIn("OPENCODE_CONFIG", self.environment)

    def test_invalid_config_is_rejected(self):
        self.write("config/profiles/example.json", "not json")
        with self.assertRaises(agent.StartupError):
            agent.load_config(self.root)

    def test_non_object_config_is_rejected(self):
        self.write("config/profiles/example.json", "[]")
        with self.assertRaisesRegex(agent.StartupError, "must be an object"):
            agent.load_config(self.root)

    def test_instruction_groups_are_merged_additively_and_repeatably(self):
        for name, content in {"tools/20.txt": "Second tool", "main/20.md": "Second main",
                              "main/10.txt": "First main", "tools/10.md": "First tool"}.items():
            self.write(f"instructions/{name}", content)
        compile_instructions(self.root / "instructions")
        merged = (self.root / "instructions/AGENTS.md").read_text()
        fragments = ["First main", "Second main", "First tool", "Second tool"]
        self.assertEqual(sorted(fragments, key=merged.index), fragments)
        compile_instructions(self.root / "instructions")
        self.assertEqual(merged, (self.root / "instructions/AGENTS.md").read_text())

    def test_instructions_are_required(self):
        with self.assertRaisesRegex(ValueError, "no instruction files"):
            compile_instructions(self.root / "instructions")
        with self.assertRaisesRegex(agent.StartupError, "missing compiled instructions"):
            agent.install_instructions(self.root, self.workspace)

    def test_start_execs_opencode_without_connectivity_checks_or_hooks(self):
        self.write("instructions/AGENTS.md", "Compiled investigation instructions")
        self.write("instructions/main/main.md", "Do not merge this at runtime")
        self.write("workspace/AGENTS.md", "Stale instructions from the previous image")
        self.write("setup/integrations/unused/check.py", "raise RuntimeError()")
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)
        with patch.object(agent.urllib.request, "build_opener") as opener, patch.object(agent.os, "chdir") as chdir, \
                patch.object(agent.os, "dup2"), patch.object(agent.os, "execvpe") as execute, \
                contextlib.redirect_stdout(io.StringIO()):
            agent.start(self.environment, self.root, self.workspace)
        opener.assert_not_called()
        chdir.assert_called_once_with(self.workspace)
        self.assertEqual(execute.call_args.args[:2], ("opencode", ["opencode", "serve", "--hostname", "127.0.0.1", "--port", "4096"]))
        self.assertEqual(execute.call_args.args[2]["MODEL_API_KEY"], "secret-canary")
        self.assertEqual((self.workspace / "AGENTS.md").read_text(), "Compiled investigation instructions")

    def test_health_only_checks_opencode(self):
        with patch.dict(os.environ, OPENCODE_PASSWORD="secret-canary"), \
                patch.object(agent.urllib.request, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b'{"version":"2.3.0","pid":123}'
            self.assertEqual(agent.healthcheck(), 0)
            self.assertEqual(opener.return_value.open.call_args.args[0].full_url, "http://127.0.0.1:4096/api/info")
            self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], 2)
            opener.return_value.open.side_effect = OSError("unavailable")
            self.assertEqual(agent.healthcheck(), 1)

    def test_http_errors_do_not_report_response_bodies(self):
        output = io.StringIO()
        with patch.dict(os.environ, OPENCODE_PASSWORD="secret-canary"), \
                patch.object(agent.urllib.request, "build_opener") as opener, contextlib.redirect_stdout(output):
            opener.return_value.open.side_effect = urllib.error.HTTPError("http://localhost", 401, "secret-canary", {}, io.BytesIO(b"secret-canary"))
            self.assertEqual(agent.healthcheck(), 1)
        self.assertNotIn("secret-canary", output.getvalue())

    def test_health_rejects_v1_or_invalid_server_info(self):
        with patch.dict(os.environ, OPENCODE_PASSWORD="secret-canary"), \
                patch.object(agent.urllib.request, "build_opener") as opener:
            response = opener.return_value.open.return_value.__enter__.return_value
            for body in (b'{"healthy":true}', b'{"version":"1.19.3","pid":123}',
                         b'{"version":"2.3.0","pid":0}', b'not json'):
                response.read.return_value = body
                self.assertEqual(agent.healthcheck(), 1)

    def test_kubeconfig_must_be_a_readable_file(self):
        self.write("instructions/AGENTS.md", "Investigate")
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)
        with self.assertRaisesRegex(agent.StartupError, "KUBECONFIG"):
            agent.start(dict(self.environment, KUBECONFIG=str(self.root / "missing")), self.root, self.workspace)


if __name__ == "__main__":
    unittest.main()
