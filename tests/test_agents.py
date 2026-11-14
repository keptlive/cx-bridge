"""Local agent definitions and scheduler tests; no real inference or accounts."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

from cx_bridge import cli
from cx_bridge.agents import AgentLibrary, iso, safe_path, parse_report
from cx_bridge.mcp import _execute_tool
from test_bridge import BridgeTestCase


class AgentTests(BridgeTestCase):
    def test_report_fields_are_optional_and_links_are_safe(self):
        def report(value):
            return parse_report("Work done.\n```cx-report\n" + json.dumps(value) + "\n```\n")
        expected = {"summary": "Filed bug", "links": [{"label": "CX-42", "url": "https://jira.example/browse/CX-42"}]}
        self.assertEqual(report(expected), expected)
        self.assertIsNone(parse_report("Ordinary response stays valid"))
        for url in ("javascript:alert(1)", "file:///secret", "https://user:password@example.com", "https://example.com/\nsecret"):
            self.assertIsNone(report({"links": [{"label": "Ticket", "url": url}]}))
        for value in ([], {"summary": 1}, {"links": "bad"}, {"links": [None]}, {"summary": "x" * 4001}):
            self.assertIsNone(report(value))
        self.assertIsNone(parse_report("```cx-report\nnot JSON\n```"))

    def setUp(self):
        super().setUp()
        self.cfg["targets"]["codex"]["command"] = [sys.executable, str(Path(__file__).with_name("fake_connector_cli.py")), "codex"]
        self.save()
        self.library = AgentLibrary(cli, self.config)

    def tearDown(self):
        self.library.stop_worker()
        deadline = time.monotonic() + 10
        while self.library.worker_status()["running"] and time.monotonic() < deadline:
            time.sleep(0.05)
        super().tearDown()

    def agent(self, **changes):
        return self.library.save_agent({"name": "Morning reader", "target": "codex", "model": "fixture-terra",
                                       "effort": "medium", "cwd": str(self.work), "markdown": "Read the scoped task.", **changes})

    def task(self, agent, **changes):
        return self.library.save_task({"agent_id": agent["id"], "name": "Daily report", "markdown": "Inspect the fixture.", **changes})

    def wait_run(self, key):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            run = self.library.run_detail(key)
            if run["state"] not in ("queued", "running"):
                return run
            time.sleep(0.05)
        self.fail("Fixture background run did not complete")

    def test_models_come_from_client_and_unknown_choices_are_rejected(self):
        models = self.library.models("codex", str(self.work))
        self.assertEqual([row["id"] for row in models], ["fixture-terra", "fixture-sol"])
        self.assertEqual(models[0]["efforts"], ["medium", "high"])
        for changes in ({"model": "invented"}, {"effort": "invented"}):
            with self.assertRaisesRegex(cli.BridgeError, "reported"):
                self.agent(**changes)
        with self.assertRaisesRegex(cli.BridgeError, "Codex"):
            self.library.models("claude", str(self.work))

    def test_named_agent_markdown_and_conflicting_external_edits(self):
        agent = self.agent()
        self.assertEqual(Path(agent["file"]).name, "AGENT.md")
        Path(agent["file"]).write_text("Externally changed", encoding="utf-8")
        with self.assertRaisesRegex(cli.BridgeError, "changed"):
            self.library.save_agent({**agent, "name": "Renamed"})
        fresh = self.library.overview()["agents"][0]
        renamed = self.library.save_agent({**fresh, "name": "Renamed"})
        self.assertEqual(renamed["markdown"], "Externally changed")
        self.assertEqual(renamed["name"], "Renamed")
        task = self.task(renamed)
        Path(task["file"]).write_text("External task", encoding="utf-8")
        with self.assertRaisesRegex(cli.BridgeError, "changed"):
            self.library.save_task({**task, "name": "New task"})

    def test_run_freezes_inputs_and_lists_generated_outputs(self):
        agent = self.agent()
        task = self.task(agent)
        run = self.library.queue_run(task["id"])
        self.library.save_task({**task, "markdown": "New task for the next run"})
        self.assertTrue(self.library.execute_next())
        detail = self.library.run_detail(run["id"])
        self.assertEqual(detail["state"], "succeeded")
        self.assertEqual(detail["model"], "fixture-terra")
        self.assertEqual(detail["inputs"][1]["text"], "Inspect the fixture.")
        self.assertIn("Inspect the fixture.", detail["result"])
        self.assertNotIn("New task for the next run", detail["result"])
        self.assertTrue(detail["job_id"])
        self.assertEqual(detail["files"][0]["path"], "RESULT.md")
        output = Path(detail["output_dir"]) / "table.csv"
        output.write_text("name,count\nfixture,1\n", encoding="utf-8")
        self.assertIn("table.csv", [row["path"] for row in self.library.run_detail(run["id"])["files"]])
        self.assertEqual(self.library.output_file(run["id"], "table.csv"), output)
        for invalid in ("../AGENT.md", str(self.work / "private.txt")):
            with self.assertRaises(cli.BridgeError):
                self.library.output_file(run["id"], invalid)

    def test_report_fields_survive_real_fixture_execution(self):
        self.cfg["targets"]["codex"]["env"] = {"FAKE_FINAL_RESPONSE": 'Done.\n```cx-report\n{"summary":"Filed fixture issue","links":[{"label":"CX-42","url":"https://jira.example/browse/CX-42"}]}\n```'}
        self.save()
        task = self.task(self.agent())
        run = self.library.queue_run(task["id"])
        self.library.execute_next()
        detail = self.library.run_detail(run["id"])
        self.assertEqual(detail["state"], "succeeded")
        self.assertEqual(detail["report"]["summary"], "Filed fixture issue")
        self.assertEqual(detail["report"]["links"][0]["label"], "CX-42")

    def test_queue_is_atomic_and_never_overlaps_one_agent(self):
        task = self.task(self.agent())
        def queue():
            try:
                return self.library.queue_run(task["id"])["id"]
            except cli.BridgeError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: queue(), range(2)))
        self.assertEqual(sum(result is not None for result in results), 1)
        self.library.execute_next()
        self.assertIsNotNone(queue())

    def test_due_once_and_repeat_skip_missed_intervals_without_duplicate_runs(self):
        now = time.time()
        task = self.task(self.agent(), enabled=True, next_run=iso(now - 10800), interval=3600)
        self.library.schedule_due(now)
        self.library.schedule_due(now)
        overview = self.library.overview()
        self.assertEqual(len(overview["runs"]), 1)
        self.assertEqual(overview["agents"][0]["tasks"][0]["next_run"], iso(now + 3600))
        self.library.execute_next()
        self.library.schedule_due(now + 3600)
        self.assertEqual(len(self.library.overview()["runs"]), 2)
        self.library.execute_next()
        once = self.task(self.agent(name="One-time reader"), enabled=True, next_run=iso(now), interval=0)
        self.library.schedule_due(now)
        self.library.schedule_due(now)
        tasks = [t for a in self.library.overview()["agents"] for t in a["tasks"]]
        saved = next(t for t in tasks if t["id"] == once["id"])
        self.assertFalse(saved["enabled"])
        self.assertIsNone(saved["next_run"])

    def test_changed_permissions_or_model_pause_existing_schedules(self):
        agent = self.agent()
        self.task(agent, enabled=True, next_run=iso(time.time() + 100), interval=3600)
        updated = self.library.save_agent({**agent, "model": "fixture-sol", "effort": "", "write": True})
        task = self.library.overview()["agents"][0]["tasks"][0]
        self.assertFalse(task["enabled"])
        with self.assertRaisesRegex(cli.BridgeError, "write access"):
            self.library.queue_run(task["id"], allow_write=False)
        with self.assertRaisesRegex(cli.BridgeError, "write access"):
            self.library.save_task({**task, "name": "Changed"}, allow_write=False)
        with self.assertRaisesRegex(cli.BridgeError, "write access"):
            self.library.save_agent({**updated, "write": False}, allow_write=False)

    def test_profile_change_fails_frozen_run_without_launching(self):
        task = self.task(self.agent())
        run = self.library.queue_run(task["id"])
        self.cfg["targets"]["codex"]["model"] = "changed-client"
        self.save()
        with patch.object(cli, "execute_job", side_effect=AssertionError("Must not launch")):
            self.library.execute_next()
        result = self.library.run_detail(run["id"])
        self.assertEqual(result["state"], "failed")
        self.assertIn("profile changed", result["error"])

    def test_missing_markdown_pauses_only_affected_schedule(self):
        now = time.time()
        broken = self.task(self.agent(), enabled=True, next_run=iso(now))
        healthy = self.task(self.agent(name="Other reader"), enabled=True, next_run=iso(now))
        Path(broken["file"]).unlink()
        self.library.schedule_due(now + 1)
        overview = self.library.overview()
        self.assertFalse(overview["agents"][0]["tasks"][0]["enabled"])
        self.assertTrue(overview["agents"][0]["tasks"][0]["file_error"])
        self.assertTrue(overview["agents"][0]["tasks"][0]["schedule_error"])
        self.assertEqual([r["task_id"] for r in overview["runs"]], [healthy["id"]])

    def test_crash_recovery_marks_uncertain_runs_without_replaying(self):
        task = self.task(self.agent())
        run = self.library.queue_run(task["id"])
        self.assertTrue(self.library.acquire_worker("old"))
        self.assertFalse(self.library.acquire_worker("competitor"))
        with self.library.db() as db:
            run["state"] = "running"
            db.execute("UPDATE runs SET state='running',data=? WHERE id=?", (json.dumps(run), run["id"]))
            db.execute("UPDATE worker SET heartbeat=0")
        self.assertTrue(self.library.acquire_worker("replacement"))
        self.assertEqual(self.library.run_detail(run["id"])["state"], "interrupted")
        self.assertFalse(self.library.execute_next())
        with self.library.db() as db:
            db.execute("UPDATE worker SET owner=NULL")

    def test_background_process_runs_after_starting_cli_exits(self):
        task = self.task(self.agent())
        run = self.library.queue_run(task["id"])
        result = subprocess.run([sys.executable, "-m", "cx_bridge", "--config", str(self.config), "scheduler", "start"],
                                env={**__import__("os").environ, "PYTHONPATH": str(Path(cli.__file__).resolve().parents[1])},
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertTrue(json.loads(result.stdout)["running"])
        self.assertEqual(self.wait_run(run["id"])["state"], "succeeded")
        self.assertTrue(self.library.worker_status()["running"])

    def test_mcp_schedule_requires_opt_in_and_exposes_md_and_results(self):
        agent = self.agent()
        args = {"agent_id": agent["id"], "name": "Scheduled fixture", "markdown": "Read fixture", "enabled": True,
                "next_run": iso(time.time() + 1), "interval": 0}
        with self.assertRaisesRegex(cli.BridgeError, "allow-schedule"):
            _execute_tool(cli, self.config, False, "claude", "bridge_task_save", args)
        error, saved = _execute_tool(cli, self.config, False, "claude", "bridge_task_save", args, allow_schedule=True)
        self.assertFalse(error)
        deadline = time.monotonic() + 15
        runs = []
        while time.monotonic() < deadline:
            runs = self.library.overview()["runs"]
            if runs:
                break
            time.sleep(0.1)
        self.assertTrue(runs)
        self.assertEqual(self.wait_run(runs[0]["id"])["state"], "succeeded")
        _, report = _execute_tool(cli, self.config, False, "claude", "bridge_agent_result", {"run_id": runs[0]["id"]})
        self.assertEqual(report["task_id"], saved["id"])
        self.assertIn("Read fixture", report["result"])

    def test_symlinked_outputs_cannot_escape_workspace(self):
        destination = self.root / "outside"
        destination.mkdir()
        link = self.work / ".cx-bridge"
        try:
            link.symlink_to(destination, target_is_directory=True)
        except OSError:
            self.skipTest("Symlinks unavailable on this Windows installation")
        with self.assertRaisesRegex(cli.BridgeError, "symlinks"):
            safe_path(self.work, ".cx-bridge/outputs")

