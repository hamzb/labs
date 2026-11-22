import json
from pathlib import Path
import re
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((ROOT / "config/opencode.json").read_text())

    def test_only_the_three_specific_mcp_servers_are_packaged(self):
        self.assertEqual(set(self.config["mcp"]["servers"]), {"prometheus", "opensearch", "kubernetes"})
        for name, executable in (("prometheus", "prometheus-mcp-server"), ("opensearch", "opensearch-mcp-server-py"),
                                 ("kubernetes", "kubernetes-mcp-server")):
            self.assertEqual(self.config["mcp"]["servers"][name]["command"][0], executable)
        self.assertNotIn("model-check", self.config.get("agents", {}))
        self.assertFalse((ROOT / "mcp").exists())
        self.assertFalse((ROOT / "compose.yaml").exists())

    def test_credentials_are_runtime_references(self):
        settings = self.config["mcp"]["servers"]["opensearch"]["environment"]
        self.assertEqual(settings["OPENSEARCH_PASSWORD"], "{env:OPENSEARCH_LOG_READER_PASSWORD}")
        self.assertEqual(settings["OPENSEARCH_USERNAME"], "{env:OPENSEARCH_LOG_READER_USERNAME}")
        self.assertEqual(settings["OPENSEARCH_DYNAMIC_CONNECTION"], "false")
        self.assertEqual(self.config["mcp"]["servers"]["kubernetes"]["environment"]["KUBECONFIG"], "{env:KUBECONFIG}")

    def test_prometheus_has_no_mutating_tools_or_fixed_listener(self):
        command = self.config["mcp"]["servers"]["prometheus"]["command"]
        self.assertNotIn("--mcp.tools=all", command)
        self.assertNotIn("--dangerous.enable-tsdb-admin-tools", command)
        self.assertIn("--web.listen-address=127.0.0.1:0", command)

    def test_kubernetes_is_read_only_and_excludes_credentials(self):
        settings = tomllib.loads((ROOT / "config/kubernetes.toml").read_text())
        self.assertTrue(settings["read_only"])
        self.assertEqual(settings["toolsets"], ["core"])
        self.assertEqual(set(settings["enabled_tools"]), {"pods_get", "pods_log", "pods_list_in_namespace", "events_list", "resources_get", "resources_list"})
        self.assertIn({"group": "", "version": "v1", "kind": "Secret"}, settings["denied_resources"])

    def test_opensearch_tool_filter_is_an_allowlist(self):
        content = (ROOT / "config/opensearch.yaml").read_text()
        pattern = next(line.strip()[3:-1] for line in content.splitlines() if line.strip().startswith("- '"))
        for name in ("ListIndexTool", "IndexMappingTool", "SearchIndexTool"):
            self.assertIsNone(re.match(pattern, name))
        for name in ("GenericOpenSearchApiTool", "SaveMemoryTool", "UnknownFutureTool"):
            self.assertIsNotNone(re.match(pattern, name))
        self.assertIn("allow_write: false", content)

    def test_lab_rbac_has_no_write_or_secret_access(self):
        content = (ROOT.parent / "lab/platform/components/40-investigator-access/manifests.yaml").read_text()
        self.assertNotIn('"*"', content)
        self.assertNotIn('"secrets"', content)
        self.assertNotIn('"pods/exec"', content)
        for verbs in re.findall(r"verbs: \[([^\]]+)\]", content):
            self.assertLessEqual({verb.strip(' "') for verb in verbs.split(",")}, {"get", "list", "watch"})


if __name__ == "__main__":
    unittest.main()
