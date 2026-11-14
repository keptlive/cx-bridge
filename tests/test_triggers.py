"""Event polling, durable deduplication and permission boundaries; no live services."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from cx_bridge import cli
from cx_bridge.agents import AgentLibrary
from cx_bridge.mcp import _execute_tool
from test_bridge import BridgeTestCase


class TriggerTests(BridgeTestCase):
    def setUp(self):
        super().setUp()
        self.cfg["targets"]["codex"]["command"] = [sys.executable, str(Path(__file__).with_name("fake_connector_cli.py")), "codex"]
        self.feed = self.work / "feed.json"
        self.feed.write_text("[]", encoding="utf-8")
        self.cfg["poll_sources"] = {"jira-fixture": {"label": "Jira fixture", "read_only": True,
            "command": [sys.executable, str(Path(__file__).with_name("fake_poll_mcp.py")), str(self.feed)],
            "tool": "recent_items", "items_path": "items", "id_field": "key", "text_field": "title"}}
        self.save()
        self.library = AgentLibrary(cli, self.config)
        self.agent = self.library.save_agent({"name": "Event reader", "target": "codex", "model": "fixture-terra",
                    "cwd": str(self.work), "markdown": "Report the new event."})
        self.task = self.library.save_task({"agent_id": self.agent["id"], "name": "Read event", "markdown": "Summarize the new item."})
        self.folder = self.work / "transcripts"
        self.folder.mkdir()

    def trigger(self, **changes):
        return self.library.triggers().save({"task_id": self.task["id"], "kind": "folder", "source": str(self.folder),
                                             "pattern": "*.md", "enabled": True, "poll_seconds": 30, **changes})

    def test_folder_baseline_stability_and_durable_no_duplicate_runs(self):
        (self.folder / "old.md").write_text("old", encoding="utf-8")
        trigger = self.trigger()
        self.library.triggers().poll(100)
        self.assertEqual(self.library.overview()["runs"], [])
        (self.folder / "new.md").write_text("new", encoding="utf-8")
        (self.folder / "ignored.txt").write_text("ignored", encoding="utf-8")
        self.library.triggers().poll(130)
        self.assertEqual(self.library.overview()["runs"], [])
        self.library.triggers().poll(160)
        runs = self.library.overview()["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["trigger"], "event")
        self.library.execute_next()
        detail = self.library.run_detail(runs[0]["id"])
        self.assertEqual(detail["events"][0]["name"], "new.md")
        self.assertIn("untrusted source data", detail["result"])
        reopened = AgentLibrary(cli, self.config)
        reopened.triggers().poll(190)
        self.assertEqual(len(reopened.overview()["runs"]), 1)
        self.assertEqual(reopened.triggers().list()[0]["pending"], 0)

    def test_mcp_source_polls_without_model_and_queues_new_ticket_once(self):
        self.feed.write_text(json.dumps([{"key": "CX-1", "title": "Existing issue", "private": "not exported"}]), encoding="utf-8")
        trigger = self.trigger(kind="mcp", source="jira-fixture")
        with patch.object(cli, "execute_job", side_effect=AssertionError("Polling must not run inference")):
            self.library.triggers().poll(100)
            self.feed.write_text(json.dumps([{"key": "CX-1", "title": "Existing issue"}, {"key": "CX-2", "title": "New issue", "private": "not exported"}]), encoding="utf-8")
            self.library.triggers().poll(130)
            self.library.triggers().poll(160)
        runs = self.library.overview()["runs"]
        self.assertEqual(len(runs), 1)
        events = self.library.run_detail(runs[0]["id"])["events"]
        self.assertEqual(events, [{"id": "CX-2", "source": "jira-fixture", "text": "New issue"}])
        self.assertEqual(self.library.triggers().source_names(), [{"id": "jira-fixture", "label": "Jira fixture"}])

    def test_busy_agent_retains_events_until_next_run_and_disable_stops_polling(self):
        trigger = self.trigger(kind="mcp", source="jira-fixture")
        self.library.triggers().poll(100)
        self.library.queue_run(self.task["id"])
        self.feed.write_text('[{"key":"CX-2","title":"new"}]', encoding="utf-8")
        self.library.triggers().poll(130)
        self.assertEqual(self.library.triggers().list()[0]["pending"], 1)
        self.library.execute_next()
        self.library.triggers().poll(160)
        self.assertEqual(len(self.library.overview()["runs"]), 2)
        fresh = self.library.triggers().list()[0]
        self.library.triggers().save({**fresh, "enabled": False})
        self.library.triggers().poll(190)
        self.assertEqual(len(self.library.overview()["runs"]), 2)

    def test_permissions_paths_source_changes_and_poll_failures(self):
        with self.assertRaisesRegex(cli.BridgeError, "allow-schedule"):
            self.library.triggers().save({"task_id": self.task["id"], "kind": "folder", "source": str(self.folder), "enabled": True}, allow_schedule=False)
        with self.assertRaises(cli.BridgeError):
            self.trigger(source=str(self.work.parent))
        trigger = self.trigger(kind="mcp", source="jira-fixture")
        self.library.triggers().poll(100)
        self.feed.write_text("not JSON", encoding="utf-8")
        self.library.triggers().poll(130)
        self.assertTrue(self.library.triggers().list()[0]["error"])
        self.assertEqual(self.library.overview()["runs"], [])
        self.cfg["poll_sources"]["jira-fixture"]["arguments"] = {"query": "changed"}
        self.save()
        self.library.triggers().poll(160)
        self.assertIn("source changed", self.library.triggers().list()[0]["error"])
        self.assertEqual(self.library.overview()["runs"], [])

    def test_agent_change_stops_trigger_and_mcp_can_attach_without_write_access(self):
        with patch("cx_bridge.agents.AgentLibrary.start_worker"):
            error, trigger = _execute_tool(cli, self.config, False, "claude", "bridge_trigger_save",
                {"task_id": self.task["id"], "kind": "folder", "source": str(self.folder), "enabled": True}, allow_schedule=True)
        self.assertFalse(error)
        self.library.save_agent({**self.agent, "model": "fixture-sol", "effort": ""})
        self.library.triggers().poll(100)
        self.assertIn("Agent model", self.library.triggers().list()[0]["error"])
        self.assertEqual(self.library.overview()["runs"], [])
