"""Killed owners, private copies, cancelling, and delivery only after display."""
import io
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from cx_bridge import cli, inbox, procs, workcopy
from cx_bridge.mcp import serve_mcp

sys.path.insert(0, str(Path(__file__).parent))
from test_bridge import SRC_ROOT, BridgeTestCase  # noqa: E402


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


def wait_until(check, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("timed out waiting")


class ReliabilityCase(BridgeTestCase):
    def setUp(self):
        super().setUp()
        self.jobs = self.root / "private jobs"
        self.children = []

    def tearDown(self):
        for process in self.children:
            if process.poll() is None:
                process.kill()
            process.wait()
        for record in self.records():
            procs.kill_tree(record.get("provider"))
        super().tearDown()

    def spawn(self, *args):
        env = {**os.environ, "PYTHONPATH": SRC_ROOT}
        process = subprocess.Popen([sys.executable, "-m", "cx_bridge", "--config", str(self.config), *args], env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.children.append(process)
        return process

    def start_stuck_job(self, *args):
        process = self.spawn("run", "-w", "-C", str(self.work), *args, "TIMEOUT")
        record = wait_until(lambda: next((r for r in self.records() if r["provider"]), None))
        wait_until(lambda: b"timeout-session" in next(self.jobs.glob("*/*/events.jsonl")).read_bytes())
        return process, record


class LockTests(ReliabilityCase):
    def test_lock_of_a_killed_process_is_free(self):
        path = self.root / "a.flock"
        code = ("import sys,time; from cx_bridge.procs import FileLock; l=FileLock(sys.argv[1]); assert l.acquire(); "
                "print('held', flush=True); time.sleep(60)")
        holder = subprocess.Popen([sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE,
                                  env={**os.environ, "PYTHONPATH": SRC_ROOT})
        self.children.append(holder)
        holder.stdout.readline()
        lock = procs.FileLock(path)
        self.assertFalse(lock.acquire())
        holder.kill()
        holder.wait()
        holder.stdout.close()
        self.assertTrue(lock.acquire(timeout=5))
        lock.release()

    def test_lock_files_left_by_older_versions_do_not_block(self):
        (self.jobs / ".locks").mkdir(parents=True)
        (self.jobs / ".locks/inbox.lock").write_text("999999")
        started = time.monotonic()
        self.assertEqual(self.call("say", "--to", "codex", "--inbox-only", "*", "hello")[0], 0)
        self.assertLess(time.monotonic() - started, 2)

    def test_second_writer_in_a_tree_is_refused_but_a_copy_is_not(self):
        inner = self.work / "inner"
        inner.mkdir()
        with cli.tree_lock(self.jobs.resolve(), self.work):
            for path in (self.work, inner):
                code, _, err = self.call("run", "-w", "-C", str(path), "WRITE a.txt=1")
                self.assertEqual(code, 1)
                self.assertIn("Another write job is using", err)
            self.assertEqual(self.call("run", "-C", str(self.work), "read only is fine")[0], 0)
            if shutil.which("git"):
                self.assertEqual(self.call("run", "-w", "--copy", "-C", str(self.work), "WRITE a.txt=1")[0], 0)
        self.assertFalse((self.work / "a.txt").exists())
        self.assertEqual(self.call("run", "-w", "-C", str(self.work), "WRITE a.txt=1")[0], 0)
        self.assertTrue((self.work / "a.txt").exists())

    def test_reused_pid_is_never_killed(self):
        victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=os.name != "nt")
        self.children.append(victim)
        identity = procs.identify(victim.pid)
        self.assertTrue(procs.is_alive(identity))
        self.assertFalse(procs.kill_tree({**identity, "start": "another process"}))
        self.assertIsNone(victim.poll())
        self.assertTrue(procs.kill_tree(identity))
        victim.wait(10)
        self.assertFalse(procs.is_alive(identity))


class KilledJobTests(ReliabilityCase):
    def test_killed_runner_is_seen_cancelled_and_resumed(self):
        process, record = self.start_stuck_job()
        process.kill()
        process.wait()
        row = json.loads(self.call("jobs", "--json")[1])[0]
        self.assertEqual(row["status"], "orphaned")
        code, _, err = self.call("resume", record["id"], "again")
        self.assertEqual(code, 1)
        self.assertIn("cx-bridge cancel", err)
        # Its provider can still edit the tree, so a new writer has to wait too.
        code, _, err = self.call("run", "-w", "-C", str(self.work), "WRITE b.txt=1")
        self.assertEqual(code, 1)
        self.assertIn("bridge process died", err)
        child = int((self.work / "child.pid").read_text())
        self.assertEqual(self.call("cancel", record["id"])[0], 0)
        job = json.loads(self.call("show", record["id"])[1])
        self.assertEqual((job["status"], job["session"]), ("cancelled", "timeout-session"))
        self.assertFalse(procs.is_alive(record["provider"]))
        wait_until(lambda: procs._start_marker(child) is None)
        self.assertEqual(self.call("resume", record["id"], "again")[0], 0)

    def test_killed_runner_and_provider_read_as_interrupted(self):
        process, record = self.start_stuck_job()
        process.kill()
        process.wait()
        procs.kill_tree(record["provider"])
        wait_until(lambda: not procs.is_alive(record["provider"]))
        job = json.loads(self.call("show", record["id"])[1])
        self.assertEqual((job["status"], job["error"], job["session"]), ("interrupted", "runner_exited", "timeout-session"))

    def test_cancel_from_another_process(self):
        process, record = self.start_stuck_job()
        self.assertEqual(self.call("cancel", record["id"])[0], 0)
        self.assertEqual(process.wait(20), 130)
        job = self.records()[0]
        self.assertEqual((job["status"], job["exit_code"]), ("cancelled", 130))
        code, _, err = self.call("cancel", record["id"])
        self.assertEqual(code, 1)
        self.assertIn("not running", err)

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs /proc")
    def test_provider_is_found_when_its_runner_died_before_recording_it(self):
        process, record = self.start_stuck_job()
        process.kill()
        process.wait()
        file = next(self.jobs.glob("*/*/job.json"))
        file.write_text(json.dumps({**record, "provider": None}))
        self.assertEqual(json.loads(self.call("show", record["id"])[1])["status"], "orphaned")
        self.assertEqual(self.call("cancel", record["id"])[0], 0)
        self.assertFalse(procs.is_alive(record["provider"]))

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs /proc")
    def test_group_without_its_leader_is_killed_only_when_it_carries_the_job_tag(self):
        code = ("import subprocess,sys; p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
                "print(p.pid, flush=True)")
        for tag, expected in (("ours", True), ("other", False)):
            leader = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, start_new_session=True,
                                      env={**os.environ, procs.TAG_VARIABLE: tag})
            child = int(leader.stdout.readline())
            leader.wait()
            leader.stdout.close()
            identity = {"pid": leader.pid, "start": "gone", "platform": sys.platform, "tag": "ours"}
            self.assertEqual(procs.kill_tree(identity), expected)
            if expected:
                wait_until(lambda: procs._start_marker(child) is None)
            else:
                self.assertIsNotNone(procs._start_marker(child))
                os.kill(child, signal.SIGKILL)

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs /proc")
    def test_child_in_its_own_process_group_keeps_the_job_orphaned_until_cancelled(self):
        process, record = self.start_stuck_job()
        env = {**os.environ, procs.TAG_VARIABLE: record["id"]}
        stray = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], env=env, start_new_session=True)
        self.children.append(stray)
        process.kill()
        process.wait()
        os.killpg(record["provider"]["pid"], signal.SIGKILL)
        wait_until(lambda: procs._start_marker(record["provider"]["pid"]) is None)
        self.assertEqual(json.loads(self.call("jobs", "--json")[1])[0]["status"], "orphaned")
        self.assertEqual(self.call("cancel", record["id"])[0], 0)
        self.assertEqual(stray.wait(10), -signal.SIGKILL)

    def test_cancel_of_a_job_of_another_system_leaves_no_request(self):
        process, record = self.start_stuck_job()
        file = next(self.jobs.glob("*/*/job.json"))
        cli.write_json(file, {**record, "runner": {**record["runner"], "platform": "other"}})
        self.assertEqual(self.call("cancel", record["id"])[0], 1)
        self.assertFalse((file.parent / cli.CANCEL_FILE).exists())

    def test_status_check_in_progress_does_not_let_a_second_writer_in(self):
        process, record = self.start_stuck_job()
        process.kill()
        process.wait()
        file = next(self.jobs.glob("*/*/job.json"))
        checking = procs.FileLock(file.parent / "job.lock")
        self.assertTrue(checking.acquire(timeout=5))
        threading.Timer(0.5, checking.release).start()
        code, _, err = self.call("run", "-w", "-C", str(self.work), "WRITE b.txt=1")
        self.assertEqual(code, 1)
        self.assertIn("cx-bridge cancel", err)

    def test_job_of_another_system_is_left_alone(self):
        self.call("run", "-C", str(self.work), "x")
        file = next(self.jobs.glob("*/*/job.json"))
        record = json.loads(file.read_text())
        record.update(status="running")
        record["runner"]["platform"] = "another"
        file.write_text(json.dumps(record))
        self.assertEqual(json.loads(self.call("show", record["id"])[1])["status"], "running")
        self.assertIn("cancel it from there", self.call("cancel", record["id"])[2])

    @unittest.skipIf(os.name == "nt", "Windows has no SIGTERM delivery")
    def test_sigterm_stops_the_provider_and_records_the_end(self):
        process, record = self.start_stuck_job()
        process.send_signal(signal.SIGTERM)
        self.assertEqual(process.wait(20), 130)
        self.assertEqual((self.records()[0]["status"], self.records()[0]["session"]), ("interrupted", "timeout-session"))
        self.assertFalse(procs.is_alive(record["provider"]))

    def test_running_record_from_an_older_version_can_be_closed(self):
        self.call("run", "-C", str(self.work), "x")
        file = next(self.jobs.glob("*/*/job.json"))
        record = json.loads(file.read_text())
        record.update(status="running")
        del record["runner"]
        file.write_text(json.dumps(record))
        self.assertEqual(self.call("cancel", record["id"])[0], 0)
        self.assertEqual(self.records()[0]["status"], "cancelled")


@unittest.skipUnless(shutil.which("git"), "git is required for private copies")
class CopyTests(ReliabilityCase):
    def setUp(self):
        super().setUp()
        git(self.work, "init", "-q")
        (self.work / "a.txt").write_text("one\n")
        (self.work / "gone.txt").write_text("bye\n")
        (self.work / ".gitignore").write_text("*.log\nlocal/\n")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "first")

    def job(self, prompt, *extra):
        code, out, err = self.call("run", "-w", "--copy", "-C", str(self.work), *extra, prompt)
        self.assertEqual(code, 0, err)
        return self.records()[-1] if len(self.records()) == 1 else max(self.records(), key=lambda r: r["started_at"]), out, err

    def apply(self, record, key="diff"):
        subprocess.run(workcopy.apply_command(record["cwd"], record["changes"][key]), check=True, capture_output=True)

    def test_two_overlapping_jobs_on_one_tree_keep_their_own_edits(self):
        flag = self.root / "go"
        results = {}

        def run(name):
            results[name] = self.spawn("run", "-w", "--copy", "-n", name, "-C", str(self.work),
                                       f"WRITE {name}.txt=by {name}\nWAITFOR {flag}\nLIST").wait(60)

        threads = [threading.Thread(target=run, args=(name,)) for name in ("first", "second")]
        for thread in threads:
            thread.start()
        wait_until(lambda: len([r for r in self.records() if r["provider"] and list(Path(r["copy"]["path"]).glob("*[td].txt"))]) == 2)
        wait_until(lambda: all((Path(r["copy"]["path"]) / (r["name"] + ".txt")).exists() for r in self.records()))
        flag.touch()
        for thread in threads:
            thread.join()
        self.assertEqual(results, {"first": 0, "second": 0})
        self.assertEqual(git(self.work, "status", "--porcelain"), "")
        for record in self.records():
            self.assertEqual(record["changes"]["files"], [{"status": "A", "path": record["name"] + ".txt"}])
            self.apply(record)
        self.assertEqual((self.work / "first.txt").read_text(), "by first\n")
        self.assertEqual((self.work / "second.txt").read_text(), "by second\n")

    def test_secrets_ignored_files_and_history_stay_out(self):
        key = "-----BEGIN " + "PRIVATE KEY-----\n" + "A" * 64 + "\n"
        for name, text in ((".env", "X=1"), ("server.key", "k"), ("notes.txt", key), ("debug.log", "noise"),
                           (".env.example", "X="), (".aws/config", "c")):
            (self.work / name).parent.mkdir(exist_ok=True)
            (self.work / name).write_text(text)
        git(self.work, "add", "-f", ".env")
        git(self.work, "commit", "-qm", "oops")
        git(self.work, "remote", "add", "origin", "https://user:token@example.invalid/x.git")
        record, out, _ = self.job("LIST")
        files = out.split("FILES ")[1].split()
        self.assertEqual(files, [".env.example", ".gitignore", "a.txt", "gone.txt"])
        copy = Path(record["copy"]["path"])
        self.assertEqual(git(copy, "log", "--format=%s").split("\n")[0], "State of HEAD")
        self.assertEqual(git(copy, "remote"), "")
        self.assertNotIn(".env\n", git(copy, "ls-tree", "-r", "--name-only", "HEAD"))
        self.assertEqual(record["changes"]["files"], [])
        prompt = next(self.jobs.glob("*/*/prompt.txt")).read_text()
        self.assertIn('".env"', prompt)
        self.assertNotIn("X=1", prompt)

    def test_diff_covers_add_change_delete_binary_and_survives_uncommitted_work(self):
        (self.work / "a.txt").write_text("one\nuncommitted\n")
        (self.work / "run.sh").write_text("#!/bin/sh\n")
        (self.work / "run.sh").chmod(0o755)
        record, _, err = self.job("WRITE a.txt=two\nWRITE new dir/ü.txt=new\nDELETE gone.txt\nWRITE x.log=ignored")
        self.assertEqual({(f["status"], f["path"]) for f in record["changes"]["files"]},
                         {("M", "a.txt"), ("A", "new dir/ü.txt"), ("D", "gone.txt")})
        self.assertEqual(record["changes"]["ignored"], ["x.log"])
        self.assertIn("apply with: git -C", err)
        self.apply(record)
        self.assertEqual((self.work / "a.txt").read_text(), "two\n")
        self.assertEqual((self.work / "new dir/ü.txt").read_text(encoding="utf-8"), "new\n")
        self.assertFalse((self.work / "gone.txt").exists())
        self.assertTrue((self.work / "run.sh").exists())

    def test_resume_returns_a_diff_for_the_turn_and_for_all_turns(self):
        first, _, _ = self.job("WRITE a.txt=two")
        code, _, err = self.call("resume", first["id"], "WRITE b.txt=three")
        self.assertEqual(code, 0, err)
        second = next(r for r in self.records() if r["parent"])
        self.assertEqual(second["changes"]["files"], [{"status": "A", "path": "b.txt"}])
        self.apply(second, "total_diff")
        self.assertEqual((self.work / "a.txt").read_text(), "two\n")
        self.assertEqual((self.work / "b.txt").read_text(), "three\n")

    def test_killed_copy_job_still_returns_its_edits(self):
        process, record = self.start_stuck_job("--copy")
        process.kill()
        process.wait()
        self.assertEqual(self.call("cancel", record["id"])[0], 0)
        self.assertIn({"status": "A", "path": "child.pid"}, self.records()[0]["changes"]["files"])

    def test_diff_applies_from_a_subdirectory_and_outside_git(self):
        sub = self.work / "pkg"
        sub.mkdir()
        (sub / "m.txt").write_text("m\n")
        plain = self.root / "plain"
        plain.mkdir()
        (plain / "p.txt").write_text("p\n")
        (plain / "node_modules").mkdir()
        (plain / "node_modules/x.js").write_text("x")
        for folder, name in ((sub, "m.txt"), (plain, "p.txt")):
            self.assertEqual(self.call("run", "-w", "--copy", "-C", str(folder), f"WRITE {name}=changed\nLIST")[0], 0)
            record = next(r for r in self.records() if r["cwd"] == str(folder.resolve()))
            self.assertEqual([f["path"] for f in record["changes"]["files"]], [name])
            self.assertFalse((Path(record["copy"]["path"]) / "node_modules").exists())
            self.apply(record)
            self.assertEqual((folder / name).read_text(), "changed\n")

    def test_review_copy_shows_the_same_changes_and_is_removed(self):
        git(self.work, "branch", "start")
        (self.work / "a.txt").write_text("committed later\n")
        git(self.work, "commit", "-qam", "second")
        (self.work / "a.txt").write_text("not committed\n")
        (self.work / "new.txt").write_text("untracked\n")
        copy = workcopy.create(self.work, self.root / "copies/one", self.root, "start", review=True)
        given = (Path(copy["path"]) / workcopy.REVIEW_DIFF).read_text()
        self.assertIn("+committed later", given)
        self.assertNotIn("not committed", given)
        (self.root / "two").mkdir()
        second = workcopy.create(self.work, self.root / "copies/two", self.root / "two", review=True)
        given = (Path(second["path"]) / workcopy.REVIEW_DIFF).read_text()
        self.assertIn("+not committed", given)
        self.assertIn("+untracked", given)
        self.assertIn("+not committed", git(copy["path"], "diff", "HEAD"))
        self.assertIn("+committed later", git(copy["path"], "diff", "cx-base..HEAD"))
        self.assertEqual(self.call("review", "--copy", "--base", "start", "-C", str(self.work))[0], 0)
        record = self.records()[0]
        self.assertFalse(Path(record["copy"]["path"]).exists())
        self.assertIn("cx-base..HEAD", next(self.jobs.glob("*/*/prompt.txt")).read_text())

    def test_links_out_of_the_tree_are_not_followed(self):
        outside = self.root / "outside.txt"
        outside.write_text("private")
        try:
            os.symlink(outside, self.work / "link.txt")
        except OSError:
            self.skipTest("symlinks are unavailable")
        record, out, _ = self.job("LIST")
        self.assertNotIn("link.txt", out.split("FILES ")[1])
        self.assertEqual(record["copy"]["skipped"], [{"path": "link.txt", "reason": "link"}])

    def test_tracked_folder_replaced_by_a_link_is_not_followed(self):
        (self.work / "cfg").mkdir()
        (self.work / "cfg/config.txt").write_text("inside")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "cfg")
        shutil.rmtree(self.work / "cfg")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "config.txt").write_text("private")
        try:
            os.symlink(outside, self.work / "cfg", target_is_directory=True)
        except OSError:
            self.skipTest("symlinks are unavailable")
        record, out, _ = self.job("LIST")
        self.assertNotIn("cfg", out.split("FILES ")[1])

    def test_failed_copy_of_a_nameless_root_removes_only_its_own_folder(self):
        copies = self.root / "copies"
        (copies / "another job").mkdir(parents=True)
        folder = copies / "mine"
        self.assertEqual(workcopy.copy_path(Path(self.work.anchor), folder), folder / "workspace")
        folder.mkdir()
        workcopy.remove({"folder": str(folder), "path": str(folder / "workspace")})
        self.assertEqual([p.name for p in copies.iterdir()], ["another job"])

    def test_unreadable_repository_is_refused(self):
        (self.work / "local").mkdir()
        (self.work / "local/settings.json").write_text("private")
        (self.work / ".git/HEAD").unlink()
        code, _, err = self.call("run", "--copy", "-C", str(self.work), "LIST")
        self.assertEqual(code, 1)
        self.assertIn("git cannot read", err)

    def test_tracked_files_in_usually_ignored_folders_are_in_the_diff(self):
        (self.work / "dist").mkdir()
        (self.work / "dist/index.js").write_text("one\n")
        (self.work / "kept.log").write_text("one\n")
        git(self.work, "add", "-f", "dist/index.js", "kept.log")
        record, _, _ = self.job("WRITE dist/index.js=two\nWRITE kept.log=two")
        self.assertEqual([f["path"] for f in record["changes"]["files"]], ["dist/index.js", "kept.log"])

    @unittest.skipIf(os.name == "nt", "no executable bit")
    def test_executable_bit_is_in_the_diff(self):
        copy = workcopy.create(self.work, self.root / "copies/x", self.root)
        (Path(copy["path"]) / "a.txt").chmod(0o755)
        changes = workcopy.collect(copy, copy["base_tree"], self.root)
        self.assertIn("new mode 100755", Path(changes["diff"]).read_text())

    def test_recreated_secret_does_not_spoil_the_diff(self):
        (self.work / "server.pem").write_text("real")
        git(self.work, "add", "-A")
        record, _, err = self.job("WRITE server.pem=fake\nWRITE a.txt=two")
        self.assertEqual(record["changes"]["recreated"], ["server.pem"])
        self.assertIn("server.pem", err)
        self.apply(record)
        self.assertEqual(((self.work / "a.txt").read_text(), (self.work / "server.pem").read_text()), ("two\n", "real"))

    def test_diff_applies_to_crlf_files_that_git_normalizes(self):
        (self.work / ".gitattributes").write_text("*.bat text eol=crlf\n")
        (self.work / "run.bat").write_bytes(b"one\r\ntwo\r\n")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "bat")
        record = self.job("WRITE x.txt=1")[0]
        copy = record["copy"]
        Path(copy["path"], "run.bat").write_bytes(b"one\r\nTWO\r\n")
        record["changes"] = workcopy.collect(copy, record["turn_tree"], self.root)
        self.apply(record)
        self.assertEqual((self.work / "run.bat").read_bytes(), b"one\r\nTWO\r\n")

    def test_review_diff_ignores_line_endings_and_modes_that_only_differ_on_disk(self):
        (self.work / "tool.sh").write_bytes(b"#!/bin/sh\necho\n")
        (self.work / "tool.sh").chmod(0o755)
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "tool")
        git(self.work, "config", "core.autocrlf", "true")
        (self.work / "tool.sh").write_bytes(b"#!/bin/sh\r\necho\r\n")
        (self.work / "a.txt").write_bytes(b"changed\r\n")
        with patch.object(workcopy, "_keeps_modes", return_value=False):
            copy = workcopy.create(self.work, self.root / "c", self.root, review=True)
        diff = Path(copy["path"], workcopy.REVIEW_DIFF).read_text()
        self.assertIn("+changed", diff)
        self.assertNotIn("tool.sh", diff)

    def test_new_files_in_a_folder_named_like_build_output_are_in_the_diff(self):
        (self.work / "src/target").mkdir(parents=True)
        (self.work / "src/target/x86.py").write_text("1\n")
        git(self.work, "add", "-A")
        git(self.work, "commit", "-qm", "target")
        record = self.job("WRITE src/target/arm64.py=2\nWRITE node_modules/m/i.js=3")[0]
        self.assertEqual([f["path"] for f in record["changes"]["files"]], ["src/target/arm64.py"])

    @unittest.skipIf(os.name == "nt", "needs symlinks")
    def test_files_below_a_withheld_path_count_as_recreated(self):
        (self.root / "outside").mkdir()
        os.symlink(self.root / "outside", self.work / "vendor")
        record = self.job("WRITE vendor/helper.py=1")[0]
        self.assertEqual(record["changes"]["files"], [])
        self.assertEqual(record["changes"]["recreated"], ["vendor/helper.py"])
        self.assertIsNone(record["changes"]["diff"])

    def test_total_diff_is_never_empty(self):
        (self.work / ".env").write_text("A=1\n")
        first = self.job("WRITE a.txt=two")[0]
        self.call("resume", first["id"], "WRITE a.txt=one\nWRITE .env=x")
        second = next(r for r in self.records() if r["parent"])
        self.assertIsNone(second["changes"]["total_diff"])

    def test_key_inside_json_is_withheld(self):
        key = "-----BEGIN PRIVATE " + "KEY-----\n" + "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSj" * 2
        (self.work / "gcp-prod.json").write_text(json.dumps({"private_key": key}))
        record = self.job("LIST")[0]
        self.assertIn({"path": "gcp-prod.json", "reason": "secret"}, record["copy"]["skipped"])

    def test_clean_keeps_a_copy_that_was_resumed_while_it_ran(self):
        record = self.job("WRITE a.txt=two")[0]
        file = next(self.jobs.glob("*/*/job.json"))
        os.utime(file, (time.time() - 30 * 86400,) * 2)
        real = cli.tree_lock

        def resumed_just_before(root, path, job_file=None):
            os.utime(file)
            return real(root, path, job_file)

        with patch.object(cli, "tree_lock", resumed_just_before):
            self.assertEqual(self.call("clean")[1], "")
        self.assertTrue(Path(record["copy"]["path"]).exists())

    def test_resumed_job_runs_in_the_same_folder_after_its_copy_was_removed(self):
        self.assertEqual(self.call("run", "--copy", "-C", str(self.work), "LIST")[0], 0)
        first = self.records()[0]
        self.assertFalse(Path(first["copy"]["path"]).exists())
        self.assertEqual(self.call("resume", first["id"], "LIST")[0], 0)
        second = next(r for r in self.records() if r["parent"])
        self.assertEqual(second["copy"]["path"], first["copy"]["path"])

    def test_abandoned_read_only_job_leaves_no_copy(self):
        process = self.spawn("run", "--copy", "-C", str(self.work), "TIMEOUT")
        record = wait_until(lambda: next((r for r in self.records() if r["provider"]), None))
        process.kill()
        process.wait()
        self.call("cancel", record["id"])
        self.assertFalse(Path(record["copy"]["folder"]).exists())

    def test_two_records_of_one_copy_cannot_write_at_once(self):
        first, _, _ = self.job("WRITE a.txt=two")
        with cli.tree_lock(self.jobs.resolve(), first["copy"]["path"]):
            code, _, err = self.call("resume", first["id"], "WRITE a.txt=three")
            self.assertEqual(code, 1)
            self.assertIn("Another write job", err)
            old = time.time() - 30 * 86400
            for file in self.jobs.glob("*/*/job.json"):
                os.utime(file, (old, old))
            self.assertEqual(self.call("clean")[1], "")
        self.assertTrue(Path(first["copy"]["path"]).exists())

    def test_edits_are_collected_before_the_locks_are_released(self):
        seen = []
        real = workcopy.collect

        def collect(copy, *args):
            try:
                with cli.tree_lock(self.jobs.resolve(), copy["path"]):
                    seen.append("free")
            except cli.BridgeError:
                seen.append("held")
            return real(copy, *args)

        first, _, _ = self.job("WRITE a.txt=two")
        with patch.object(workcopy, "collect", collect):
            self.assertEqual(self.call("resume", first["id"], "WRITE b.txt=x")[0], 0)
        self.assertEqual(seen, ["held"])

    def test_handoff_after_a_resume_carries_every_unapplied_edit(self):
        first, _, _ = self.job("WRITE a.txt=two")
        self.call("resume", first["id"], "WRITE b.txt=three")
        second = next(r for r in self.records() if r["parent"])
        out = self.call("handoff", second["id"], "--to", "claude", "check it")[1]
        self.assertIn("+two", out)
        self.assertIn("+three", out)

    def test_agent_cannot_redirect_the_baseline(self):
        record, _, _ = self.job("WRITE .git/config=[core]\nWRITE a.txt=two")
        self.assertEqual([f["path"] for f in record["changes"]["files"]], ["a.txt"])

    def test_handoff_carries_the_diff_and_clean_keeps_it(self):
        record, _, _ = self.job("WRITE a.txt=two")
        code, out, _ = self.call("handoff", record["id"], "--to", "claude", "check it")
        self.assertEqual(code, 0)
        self.assertIn("+two", out)
        path = Path(record["copy"]["path"])
        self.assertEqual(self.call("clean")[1], "")
        self.assertTrue(path.exists())
        old = time.time() - 30 * 86400
        for file in self.jobs.glob("*/*/job.json"):
            os.utime(file, (old, old))
        self.assertIn("would delete", self.call("clean", "--dry-run")[1])
        self.assertTrue(path.exists())
        self.assertIn(str(path), self.call("clean")[1])
        self.assertFalse(path.exists())
        self.assertTrue(Path(record["changes"]["diff"]).exists())
        self.assertEqual(self.call("resume", record["id"], "WRITE a.txt=three")[0], 0)

    def test_copy_dir_is_used_for_an_unreachable_workspace_and_kept_out_of_the_signature(self):
        self.call("run", "-C", str(self.work), "x")
        self.cfg["targets"]["codex"]["copy_dir"] = str(self.root / "copies")
        self.save()
        real = cli.native_path

        def unreachable(path, target):
            if Path(path) == self.work.resolve():
                raise cli.BridgeError("unreachable")
            return real(path, target)

        self.assertEqual(self.call("resume", self.records()[0]["id"], "y")[0], 0)
        with patch.object(cli, "native_path", unreachable):
            code, _, err = self.call("run", "-w", "-C", str(self.work), "WRITE a.txt=two")
        self.assertEqual(code, 0, err)
        record = next(r for r in self.records() if r["copy"])
        self.assertTrue(record["copy"]["path"].startswith(str(self.root / "copies")))
        self.assertEqual((self.work / "a.txt").read_text(), "one\n")


class DeliveryTests(ReliabilityCase):
    def statuses(self):
        return [json.loads(f.read_text(encoding="utf-8"))["status"] for f in sorted((self.jobs / "inbox/messages").glob("*.json"))]

    def post_one(self):
        self.call("say", "--to", "claude", "--inbox-only", "*", "hello")
        return next((self.jobs / "inbox/messages").glob("*.json"))

    def hook(self, stdout):
        payload = json.dumps({"session_id": "s", "cwd": str(self.work), "hook_event_name": "UserPromptSubmit"}).encode()
        with patch("sys.stdin", io.TextIOWrapper(io.BytesIO(payload))), patch("sys.stdout", stdout), patch("sys.stderr", io.StringIO()):
            return cli.main(["--config", str(self.config), "hook", "claude"])

    def test_message_is_delivered_only_after_the_hook_has_printed_it(self):
        self.call("say", "--to", "claude", "--inbox-only", "*", "hello")

        class Broken(io.StringIO):
            def flush(self):
                raise BrokenPipeError()

        self.hook(Broken())
        self.assertEqual(self.statuses(), ["pending"])
        out = io.StringIO()
        self.assertEqual(self.hook(out), 0)
        self.assertIn("hello", out.getvalue())
        self.assertEqual(self.statuses(), ["delivered"])
        again = io.StringIO()
        self.hook(again)
        self.assertEqual(again.getvalue(), "")

    def test_claim_of_a_dead_reader_runs_out(self):
        self.call("say", "--to", "claude", "--inbox-only", "*", "hello")
        claimed = inbox.list_messages(self.jobs, target="claude", claim=True)
        self.assertEqual(len(claimed), 1)
        self.assertEqual(self.statuses(), ["pending"])
        self.assertEqual(inbox.list_messages(self.jobs, target="claude", claim=True), [])
        with patch.object(inbox.time, "time", return_value=time.time() + inbox.CLAIM_SECONDS + 1):
            second = inbox.list_messages(self.jobs, target="claude", claim=True)
        self.assertEqual(len(second), 1)
        inbox.confirm_delivery(self.jobs, claimed)  # the first reader lost its claim
        self.assertEqual(self.statuses(), ["pending"])
        inbox.confirm_delivery(self.jobs, second)
        self.assertEqual(self.statuses(), ["delivered"])

    def test_mcp_claim_is_confirmed_after_the_reply_is_written(self):
        self.call("say", "--to", "claude", "--inbox-only", "*", "hello")
        frame = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "bridge_inbox", "arguments": {"target": "claude"}}}).encode() + b"\n"

        class Broken(io.BytesIO):
            def flush(self):
                raise BrokenPipeError()

        with self.assertRaises(BrokenPipeError):
            serve_mcp(cli, self.config, instream=io.BytesIO(frame), outstream=Broken())
        self.assertEqual(self.statuses(), ["pending"])
        for file in (self.jobs / "inbox/messages").glob("*.json"):
            row = json.loads(file.read_text(encoding="utf-8"))
            del row["claim"]
            file.write_text(json.dumps(row), encoding="utf-8")
        serve_mcp(cli, self.config, instream=io.BytesIO(frame), outstream=io.BytesIO())
        self.assertEqual(self.statuses(), ["delivered"])

    def test_broken_pipe_returns_only_the_messages_not_yet_shown(self):
        for body in ("one", "two"):
            self.call("say", "--to", "codex", "--inbox-only", "*", body)

        class Breaks(io.StringIO):
            def write(self, text):
                if '"two"' in text:
                    raise BrokenPipeError()
                return super().write(text)

        with patch("sys.stdout", Breaks()), patch("sys.stderr", io.StringIO()):
            cli.main(["--config", str(self.config), "inbox", "--to", "codex", "--claim"])
        self.assertEqual(self.statuses(), ["delivered", "pending"])
        inbox.list_messages(self.jobs, target="codex", claim=True)
        self.assertEqual(json.loads(self.call("inbox", "--to", "codex", "--json")[1])[0]["status"], "pending")

    def test_mcp_answers_once_and_finishes_short_writes(self):
        self.call("say", "--to", "claude", "--inbox-only", "*", "hello")
        frame = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "bridge_inbox", "arguments": {"target": "claude"}}}).encode() + b"\n"

        class Slow(io.BytesIO):
            def write(self, data):
                return super().write(bytes(data[:10]))

        out = Slow()
        with patch("cx_bridge.mcp.confirm_delivery", side_effect=inbox.BridgeError("busy")):
            serve_mcp(cli, self.config, instream=io.BytesIO(frame), outstream=out)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("hello", lines[0].decode())

    def test_hook_output_stays_short_and_leaves_the_rest_for_next_time(self):
        for number in range(3):
            self.call("say", "--to", "claude", "--inbox-only", "*", f"m{number} " + "x" * 5000)
        first, second, third = io.StringIO(), io.StringIO(), io.StringIO()
        for out in (first, second, third):
            self.hook(out)
        for number, out in enumerate((first, second, third)):
            self.assertIn(f"m{number} ", out.getvalue())
            self.assertLess(len(out.getvalue()), 10000)

    def test_claim_with_all_leaves_finished_messages_alone(self):
        message = self.post_one()
        self.call("inbox", "--claim")
        out = json.loads(self.call("inbox", "--claim", "--all", "--json")[1])
        self.assertEqual(out, [])
        self.assertNotIn("claim", json.loads(message.read_text()))

    def test_shown_message_is_not_released_when_recording_fails(self):
        message = self.post_one()
        with patch.object(cli, "confirm_delivery", side_effect=cli.BridgeError("busy")):
            self.call("inbox", "--claim")
        self.assertIn("claim", json.loads(message.read_text()))

    def test_claimed_json_says_when_and_to_whom(self):
        self.post_one()
        shown = json.loads(self.call("inbox", "--claim", "--json")[1])[0]
        self.assertTrue(shown["delivered_at"] and shown["delivered_to"])

    def test_small_clock_step_does_not_free_a_claim(self):
        message = self.post_one()
        inbox.list_messages(self.jobs, claim=True)
        with patch.object(inbox.time, "time", return_value=time.time() - 2):
            self.assertEqual(inbox.list_messages(self.jobs, claim=True), [])
        self.assertTrue(message.exists())

    def test_queued_transport_is_not_reported_as_delivered(self):
        with patch.dict(os.environ, {"FAKE_QUEUE_FILE": str(self.root / "queued")}):
            code, out, _ = self.call("say", "--to", "codex", "--json", "thread-1", "hello")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["status"], "queued")


class DispatchTests(ReliabilityCase):
    def test_named_receipt_sets_an_old_report_aside(self):
        job = self.work / "JOB.md"
        job.write_text("do it")
        (self.work / "DONE.txt").write_text("old report")
        queued = self.root / "queued"
        with patch.dict(os.environ, {"FAKE_QUEUE_FILE": str(queued), "FAKE_RECEIPT": "1"}):
            code, out, err = self.call("dispatch", "thread", str(job), "--receipt", "DONE.txt", "--note", "Use tab one.", "--timeout", "5")
        self.assertEqual(code, 0, err)
        self.assertNotIn("old report", out)
        self.assertEqual((self.work / "DONE.txt").read_text(), "Fixture complete")
        self.assertEqual([p.read_text() for p in self.work.glob("DONE.before-*.txt")], ["old report"])
        self.assertIn("Use tab one.", queued.read_text())
        self.assertEqual(self.call("dispatch", "thread", str(job), "--receipt", "../x")[0], 1)


if __name__ == "__main__":
    unittest.main()
