"""Connector inventory, private panel endpoints, and native agent installation."""
import json
import base64
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from cx_bridge import cli
from cx_bridge.panel import Panel, PanelHandler
try:
    import test_bridge
except ImportError:
    from tests import test_bridge


class PanelTests(unittest.TestCase):
    setUp = test_bridge.BridgeTests.setUp
    tearDown = test_bridge.BridgeTests.tearDown
    save = test_bridge.BridgeTests.save

    def panel(self):
        fixture = str(Path(__file__).with_name("fake_connector_cli.py"))
        self.cfg["targets"]["agy"] = {"kind": "agy", "command": [sys.executable, fixture, "agy"]}
        for name in ("codex", "claude"):
            self.cfg["targets"][name]["command"] = [sys.executable, fixture, name]
        return Panel(cli, self.cfg, self.work)

    def package(self, *connectors, instructions="Use the connected service."):
        return json.dumps({"version": 1, "name": "reader", "description": "Read linked material",
                           "instructions": instructions, "connectors": list(connectors)})

    def test_scan_same_service_with_different_names_and_separate_states(self):
        result = self.panel().post("/api/connectors", {})
        rows = {(row["provider"], row["service"]): row for row in result["steps"]}
        self.assertEqual(rows["codex", "openai-docs"]["name"], "docs-work")
        self.assertIsNone(rows["codex", "openai-docs"]["command"])
        self.assertEqual(rows["codex", "linear"]["command"], "codex mcp login linear")
        self.assertEqual(rows["claude", "linear"]["command"], "claude mcp login linear-work")
        self.assertEqual(rows["claude", "gmail"]["status"], "connected")
        self.assertEqual(rows["codex", "gmail"]["command"], "/apps")
        self.assertEqual(rows["codex", "google-drive"]["source"], "Codex app")
        self.assertEqual(rows["agy", "openai-docs"]["status"], "connected")
        self.assertEqual(rows["agy", "openai-docs"]["name"], "docs-agy")
        self.assertEqual(rows["agy", "linear"]["status"], "disabled")
        self.assertEqual(rows["agy", "linear"]["command"], "agy mcp enable linear-agy")
        self.assertEqual(rows["agy", "github"]["command"], "agy mcp add github https://api.githubcopilot.com/mcp/readonly")
        self.assertNotIn("FIXTURE", json.dumps(result))

    def test_install_uses_detected_connections_and_preserves_existing_agents(self):
        panel = self.panel()
        self.assertRaisesRegex(cli.BridgeError, "Complete connector setup", panel.post, "/api/agents",
                               {"package": self.package("linear"), "target": "codex"})
        self.assertRaisesRegex(cli.BridgeError, "Complete connector setup", panel.post, "/api/agents",
                               {"package": self.package("linear"), "target": "agy"})
        body = {"package": self.package("openai-docs"), "target": "codex"}
        installed = self.work / panel.post("/api/agents", body)["path"]
        self.assertEqual(installed, self.work / ".codex/agents/reader.toml")
        self.assertIn('Use these connections from the parent session: docs-work.',
                      installed.read_text(encoding="utf-8"))
        self.assertEqual(panel.post("/api/agents", body)["path"], str(Path(".codex/agents/reader.toml")))
        with self.assertRaisesRegex(cli.BridgeError, "already exists"):
            panel.post("/api/agents", {**body, "package": self.package("openai-docs", instructions="Changed.")})
        agy_body = {"package": self.package("openai-docs"), "target": "agy"}
        agy_installed = self.work / panel.post("/api/agents", agy_body)["path"]
        self.assertEqual(agy_installed, self.work / ".agents/agents/reader/agent.md")
        agy_text = agy_installed.read_text(encoding="utf-8")
        self.assertIn('name: "reader"', agy_text)
        self.assertIn("Use these configured MCP servers: docs-agy.", agy_text)
        self.assertEqual(panel.post("/api/agents", agy_body)["path"], str(Path(".agents/agents/reader/agent.md")))
        with self.assertRaisesRegex(cli.BridgeError, "already exists"):
            panel.post("/api/agents", {**agy_body, "package": self.package("openai-docs", instructions="Changed.")})
        package = self.package("gmail")
        installed = self.work / panel.post("/api/agents", {"package": package, "target": "claude"})["path"]
        self.assertIn('mcpServers: ["claude.ai Gmail"]', installed.read_text(encoding="utf-8"))
        unsafe = json.loads(package)
        unsafe["connectors"] = [{"command": "example"}]
        with self.assertRaisesRegex(cli.BridgeError, "Invalid connector ID"):
            panel.post("/api/connectors", {"package": json.dumps(unsafe)})

    def test_http_requires_panel_token_and_rejects_foreign_origins(self):
        panel = self.panel()
        with ThreadingHTTPServer(("127.0.0.1", 0), PanelHandler) as server:
            server.panel = panel
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                with self.assertRaises(HTTPError) as denied:
                    urlopen(url + "/api/activity", timeout=5)
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
                headers = {"X-CX-Panel": panel.token, "Origin": "https://external.invalid"}
                with self.assertRaises(HTTPError) as denied:
                    urlopen(Request(url + "/api/activity", headers=headers), timeout=5)
                self.assertEqual(denied.exception.code, 403)
                denied.exception.close()
                del headers["Origin"]
                with urlopen(Request(url + "/api/activity", headers=headers), timeout=5) as response:
                    self.assertEqual(json.load(response), {"tasks": [], "messages": []})
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_agent_panel_routes_keep_outputs_scoped_and_existing_paths_available(self):
        panel = self.panel()
        self.save()
        panel.config_file = self.config
        models = panel.post("/api/models", {"target": "codex", "cwd": str(self.work)})["models"]
        agent = panel.post("/api/library/agent", {"name": "Panel agent", "target": "codex", "cwd": str(self.work),
                           "model": models[0]["id"], "markdown": "Read the task."})
        task = panel.post("/api/library/task", {"agent_id": agent["id"], "name": "Panel task", "markdown": "Report status."})
        with patch("cx_bridge.agents.AgentLibrary.start_worker") as start:
            run = panel.post("/api/library/run", {"task_id": task["id"]})
            start.assert_called_once()
        panel.library().execute_next()
        detail = panel.get("/api/library/result", {"id": [run["id"]]})
        self.assertEqual(detail["state"], "succeeded")
        output = panel.get("/api/library/output", {"id": [run["id"]], "path": ["RESULT.md"]})
        self.assertEqual(base64.b64decode(output["data"]).decode(), detail["result"])
        with self.assertRaises(cli.BridgeError):
            panel.get("/api/library/output", {"id": [run["id"]], "path": ["../../private.txt"]})
        self.assertEqual(panel.get("/api/library", {})["agents"][0]["name"], "Panel agent")
        self.assertTrue(panel.get("/api/activity", {})["tasks"])
        self.assertTrue(panel.post("/api/connectors", {})["profiles"])
        with self.assertRaises(cli.BridgeError):
            panel.post("/api/scheduler", {"action": "invented"})

    def test_library_http_permissions_and_malformed_requests(self):
        panel = self.panel()
        self.save()
        panel.config_file = self.config
        with ThreadingHTTPServer(("127.0.0.1", 0), PanelHandler) as server:
            server.panel = panel
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                for endpoint in ("/api/library", "/api/library/result?id=bad", "/api/library/output?id=bad&path=file"):
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(url + endpoint, timeout=5)
                    self.assertEqual(denied.exception.code, 403)
                headers = {"X-CX-Panel": panel.token, "Content-Type": "application/json"}
                for endpoint, data in (("/api/library/task", {"agent_id": []}), ("/api/library/run", {"task_id": 1}),
                                       ("/api/models", {"target": "codex", "cwd": []})):
                    with self.assertRaises(HTTPError) as invalid:
                        urlopen(Request(url + endpoint, data=json.dumps(data).encode(), headers=headers), timeout=5)
                    self.assertEqual(invalid.exception.code, 400)
                with urlopen(Request(url + "/api/library", headers=headers), timeout=5) as response:
                    self.assertEqual(json.load(response)["agents"], [])
                for asset in ("/", "/agents.js", "/panel.js", "/panel.css", "/themes.js", "/themes.json",
                              "/theme-expedition.css", "/theme-expedition-scene.svg"):
                    with urlopen(url + asset, timeout=5) as response:
                        self.assertTrue(response.read())
                        self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
                        self.assertIn("img-src 'self'", response.headers["Content-Security-Policy"])
                for missing in ("/theme-missing.css", "/theme-../panel.css", "/theme-celestial.css", "/theme-missing.svg"):
                    with self.assertRaises(HTTPError) as denied:
                        urlopen(Request(url + missing, headers=headers), timeout=5)
                    self.assertEqual(denied.exception.code, 404)
            finally:
                server.shutdown()
                thread.join(timeout=5)
