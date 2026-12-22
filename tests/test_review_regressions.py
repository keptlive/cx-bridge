"""Regression coverage for the seven November 13 review findings. Fixtures only."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import io
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
from unittest.mock import patch

from cx_bridge import BridgeConnector, cli
from cx_bridge.inbox import enqueue_message, list_messages
from cx_bridge.mcp import _execute_tool
from test_bridge import BridgeTestCase, FAKE, FAKE_ACP, FAKE_FRAMEWORK, SRC_ROOT


class ReviewRegressions(BridgeTestCase):
    def seed(self, target="claude", write=False):
        return BridgeConnector(self.config, allow_write=True).run(
            "fixture seed", to=target, cwd=str(self.work), write=write,
        )["job"]["id"]

    @contextlib.contextmanager
    def mcp(self):
        process = subprocess.Popen(
            [sys.executable, "-m", "cx_bridge", "--config", str(self.config), "mcp"],
            env={**os.environ, "PYTHONPATH": SRC_ROOT}, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        responses = queue.Queue()

        def read():
            for line in process.stdout:
                responses.put(json.loads(line))

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        counter = 0

        def request(method, params=None):
            nonlocal counter
            counter += 1
            frame = {"jsonrpc": "2.0", "id": counter, "method": method}
            if params is not None:
                frame["params"] = params
            process.stdin.write((json.dumps(frame) + "\n").encode())
            process.stdin.flush()
            response = responses.get(timeout=15)
            self.assertEqual(response["id"], counter)
            return response["result"]

        try:
            yield request
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            reader.join(timeout=5)
            process.stdout.close()
            process.stderr.close()

    def test_read_only_wake_cannot_inherit_write_permissions(self):
        self.cfg["targets"].update({
            "agy": {"kind": "agy", "command": [sys.executable, str(FAKE), "agy"]},
            "acp": {"kind": "acp", "command": [sys.executable, str(FAKE_ACP)]},
            "framework": {"kind": "framework", "command": [sys.executable, str(FAKE_FRAMEWORK), "--writable"],
                          "env": {"PYTHONPATH": SRC_ROOT}},
        })
        self.save()
        for target in ("claude", "agy", "acp", "framework"):
            with self.subTest(target=target):
                job = self.seed(target, write=True)
                before = len(self.records())
                sdk = BridgeConnector(self.config, allow_write=False)
                with self.assertRaisesRegex(cli.BridgeError, "read-only"):
                    sdk.say("follow-up", to=target, thread=job, wake=True)
                arguments = {"target": target, "thread": job, "wake": True, "message": "follow-up"}
                with self.assertRaisesRegex(cli.BridgeError, "read-only"):
                    _execute_tool(cli, self.config, False, "reviewer", "bridge_say", arguments)
                self.assertEqual(len(self.records()), before)
                error, result = _execute_tool(cli, self.config, True, "reviewer", "bridge_say", arguments)
                self.assertFalse(error)
                self.assertEqual(result["job"]["mode"], "workspace-write")
                self.assertEqual(result["job"]["parent"], job)
                allowed = BridgeConnector(self.config, allow_write=True).say("follow-up", to=target, thread=job, wake=True)
                self.assertEqual(allowed["job"]["mode"], "workspace-write")

    def test_wake_keeps_read_only_jobs_and_rejects_changed_saved_profiles(self):
        job = self.seed()
        sdk = BridgeConnector(self.config)
        result = sdk.say("read-only follow-up", to="claude", thread=job, wake=True)
        self.assertEqual(result["job"]["mode"], "read-only")
        self.cfg["targets"]["claude"]["model"] = "new-profile"
        self.save()
        before = len(self.records())
        with self.assertRaisesRegex(cli.BridgeError, "original target"):
            sdk.say("must not fall back", to="claude", thread=job, wake=True)
        self.assertEqual(len(self.records()), before)

    def test_parallel_sdk_methods_keep_results_and_global_streams_isolated(self):
        for letter in ("a", "b"):
            self.cfg["targets"][letter] = {"kind": "claude", "command": [sys.executable, str(FAKE), "claude"]}
        self.save()
        parents = {letter: self.seed(letter) for letter in ("a", "b")}
        sdk = BridgeConnector(self.config)
        real_invoke = cli.invoke
        for method in ("run", "resume", "handoff", "say"):
            with self.subTest(method=method):
                entered_a, entered_b, finished_a = threading.Event(), threading.Event(), threading.Event()

                def invoke(command, cwd, prompt, directory, timeout, env=None, on_start=None):
                    if "task-a" in prompt:
                        entered_a.set()
                        self.assertTrue(entered_b.wait(10))
                    else:
                        entered_b.set()
                        self.assertTrue(finished_a.wait(10))
                    return real_invoke(command, cwd, prompt, directory, timeout, env=env, on_start=on_start)

                def run(letter):
                    try:
                        task = "task-" + letter
                        if method == "run":
                            return sdk.run(task, to=letter, cwd=str(self.work))
                        if method == "resume":
                            return sdk.resume(parents[letter], task)
                        if method == "handoff":
                            return sdk.handoff(parents[letter], task, to=letter)
                        return sdk.say(task, to=letter, thread=parents[letter], wake=True)
                    finally:
                        if letter == "a":
                            finished_a.set()

                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), patch.object(cli, "invoke", invoke):
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        a = pool.submit(run, "a")
                        self.assertTrue(entered_a.wait(10))
                        b = pool.submit(run, "b")
                        result_a, result_b = a.result(timeout=20), b.result(timeout=20)
                    self.assertIs(sys.stdout, out)
                    self.assertIs(sys.stderr, err)
                self.assertIn("task-a", result_a["result"])
                self.assertNotIn("task-b", result_a["result"])
                self.assertIn("task-b", result_b["result"])
                self.assertNotIn("task-a", result_b["result"])
                self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))

    def test_inbox_identity_never_broadens_to_other_targets(self):
        root = cli.jobs_root(self.cfg)
        for target in ("claude", "codex", "reviewer"):
            enqueue_message(root, target=target, kind="claude", thread="*", body="for " + target)
        sdk = BridgeConnector(self.config, identity="framework")
        self.assertEqual(sdk.inbox(), [])
        error, result = _execute_tool(cli, self.config, False, "reviewer", "bridge_inbox", {})
        self.assertFalse(error)
        self.assertEqual([m["target"] for m in result["messages"]], ["reviewer"])
        with self.assertRaisesRegex(cli.BridgeError, "target"):
            _execute_tool(cli, self.config, False, None, "bridge_inbox", {})
        _, listed = _execute_tool(cli, self.config, False, None, "bridge_inbox", {"action": "list"})
        self.assertEqual({m["target"] for m in listed["messages"]}, {"claude", "codex"})
        self.assertEqual([m["target"] for m in sdk.inbox(target="claude")], ["claude"])
        _, claimed = _execute_tool(cli, self.config, False, None, "bridge_inbox", {"target": "codex"})
        self.assertEqual([m["target"] for m in claimed["messages"]], ["codex"])
        self.assertEqual(list_messages(root), [])

    def test_malformed_mcp_arguments_report_errors_and_keep_connection(self):
        cases = [
            ("bridge_say", {}), ("bridge_say", {"target": "claude"}),
            ("bridge_run", {"prompt": 42}), ("bridge_run", {"prompt": None}),
            ("bridge_run", {"prompt": "x", "write": "false"}),
            ("bridge_run", {"prompt": "x", "cwd": []}),
            ("bridge_run", {"prompt": "x", "timeout": float("nan")}),
            ("bridge_run", {"prompt": "x", "timeout": float("inf")}),
            ("bridge_run", {"prompt": "x", "timeout": 0}),
            ("bridge_run", {"prompt": "x", "timeout": True}),
            ("bridge_run", {"prompt": "\ud800"}),
            ("bridge_inbox", {"action": "other"}),
            ("bridge_inbox", {"limit": 0}), ("bridge_jobs", {"limit": True}),
            ("bridge_jobs", {"limit": 1.5}), ("bridge_board", {"limit": 101}),
            ("bridge_resume", {}), ("bridge_handoff", {"job": "missing"}),
            ("bridge_targets", {"unknown": True}), ("bridge_run", []),
            ([], {}), ("missing-tool", {}),
        ]
        with self.mcp() as request:
            for name, args in cases:
                with self.subTest(name=name, args=args):
                    result = request("tools/call", {"name": name, "arguments": args})
                    self.assertTrue(result["isError"])
                    self.assertEqual(request("ping"), {})
            self.assertFalse(request("tools/call", {"name": "bridge_targets", "arguments": {}})["isError"])

    def test_literal_dash_through_open_mcp_pipe_and_sdk(self):
        with self.mcp() as request:
            def tool(name, **args):
                response = request("tools/call", {"name": name, "arguments": args})
                self.assertFalse(response["isError"])
                return json.loads(response["content"][0]["text"])
            result = tool("bridge_run", target="claude", cwd=str(self.work), prompt="-", timeout=5)
            self.assertEqual(result["result"], "answer\n-")
            job = result["job"]["id"]
            self.assertEqual(tool("bridge_resume", job=job, prompt="-")["result"], "answer\n-")
            self.assertIn("\n-", tool("bridge_handoff", job=job, target="claude", prompt="-")["result"])
            self.assertEqual(tool("bridge_say", target="claude", message="-")["body"], "-")
            self.assertEqual(request("ping"), {})
        sdk = BridgeConnector(self.config)
        with patch("sys.stdin") as stdin:
            stdin.read.side_effect = AssertionError("Structured requests must not read stdin")
            result = sdk.run("-", to="claude", cwd=str(self.work))
            self.assertEqual(result["result"], "answer\n-")
            self.assertEqual(sdk.resume(result["job"]["id"], "-")["result"], "answer\n-")
            self.assertIn("\n-", sdk.handoff(result["job"]["id"], "-", to="claude")["result"])
            self.assertEqual(sdk.say("-", to="claude")["body"], "-")
        for tail in (("-",), ("session", "-")):
            with patch("sys.stdin", io.StringIO("stdin message")):
                code, output, _ = self.call("say", "--to", "claude", "--json", *tail)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(output)["body"], "stdin message")

    def test_acp_explicit_model_rejection_stops_before_prompt(self):
        self.cfg["targets"]["acp"] = {"kind": "acp", "command": [sys.executable, str(FAKE_ACP)]}
        self.save()
        for model in ("rejected-model", "unsupported-model"):
            with self.subTest(model=model):
                code, raw, _ = self.call("run", "--to", "acp", "-C", str(self.work), "-m", model, "--json", "fixture")
                result = json.loads(raw)
                self.assertEqual(code, 1)
                self.assertEqual(result["job"]["status"], "failed")
                self.assertEqual(result["job"]["session"], "acp-fresh-session")
                self.assertEqual(result["result"], "")
                events = (Path(result["directory"]) / "events.jsonl").read_text(encoding="utf-8")
                self.assertIn('"error"', events)
                self.assertNotIn('"id": 4', events)
        for args in ((), ("-m", "accepted-model")):
            code, raw, _ = self.call("run", "--to", "acp", "-C", str(self.work), *args, "--json", "fixture")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(raw)["job"]["status"], "succeeded")

    def test_dispatch_propagates_known_failures_with_and_without_wait(self):
        for token, expected, timeout in (("NONZERO", 7, "5"), ("FAIL", 1, "5"), ("TIMEOUT", 124, "1")):
            job = self.work / (token + ".md")
            job.write_text("Fixture task", encoding="utf-8")
            for wait_args in ((), ("--no-wait",)):
                with self.subTest(token=token, wait_args=wait_args):
                    code, out, err = self.call("dispatch", "--to", "claude", "--wake", "new", str(job),
                                               "--timeout", timeout, *wait_args)
                    self.assertEqual(code, expected)
                    self.assertIn("receipt:", out)
                    self.assertNotIn("Dispatch wait timed out", err)
                    msgs = list_messages(cli.jobs_root(self.cfg), include_all=True)
                    self.assertEqual(msgs[-1]["status"], "failed")

