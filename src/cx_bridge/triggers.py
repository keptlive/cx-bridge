"""Model-free polling of scoped folders and explicitly configured read-only MCP tools."""
import fnmatch
import hashlib
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
import threading
import time
import uuid

from .agents import AgentBusy, identifier, iso, revision, safe_path, text, write_text
from .inbox import BridgeError


class PollClient:
    def __init__(self, command, cwd, terminate):
        self.command, self.cwd, self.terminate = command, cwd, terminate

    def __enter__(self):
        options = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        self.process = subprocess.Popen(self.command, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, **options)
        self.responses, self.counter = Queue(maxsize=100), 0
        self.closed = threading.Event()
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()
        try:
            result = self.request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                  "clientInfo": {"name": "cx-bridge-poller", "version": "0.3.0"}})
            if result.get("protocolVersion") not in ("2024-11-05", "2025-03-26", "2025-06-18"):
                raise BridgeError("MCP poll source uses an unsupported protocol")
            self.send({"method": "notifications/initialized"})
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        self.closed.set()
        if self.process.poll() is None:
            self.terminate(self.process)
        self.process.wait(timeout=5)
        self.process.stdin.close()
        self.reader.join(timeout=5)
        self.process.stdout.close()

    def read(self):
        try:
            while not self.closed.is_set():
                raw = self.process.stdout.readline(1024 * 1024 + 1)
                if not raw or len(raw) > 1024 * 1024:
                    break
                value = json.loads(raw)
                if isinstance(value, dict) and "id" in value and "method" not in value:
                    self.responses.put_nowait(value)
                elif isinstance(value, dict) and "id" in value:
                    # No elicitation, roots, or model sampling in a background poller.
                    self.send({"id": value["id"], "error": {"code": -32601, "message": "Unsupported"}})
        except Exception:
            pass
        finally:
            try:
                self.responses.put_nowait(None)
            except Exception:
                pass

    def send(self, message):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
        self.process.stdin.flush()

    def request(self, method, params):
        self.counter += 1
        self.send({"id": self.counter, "method": method, "params": params})
        deadline = time.monotonic() + 15
        while True:
            try:
                row = self.responses.get(timeout=max(0, deadline - time.monotonic()))
            except Empty as exc:
                raise BridgeError("MCP poll source timed out") from exc
            if row is None:
                raise BridgeError("MCP poll source closed its connection")
            if row.get("id") != self.counter:
                continue
            if "error" in row or not isinstance(row.get("result"), dict):
                raise BridgeError("MCP poll source rejected the request; inspect its local configuration")
            return row["result"]


def field(value, path):
    for part in path.split(".") if path else []:
        if not isinstance(value, dict) or part not in value:
            raise BridgeError("MCP poll result does not match the configured field mapping")
        value = value[part]
    return value


class Triggers:
    def __init__(self, library):
        self.library = library
        with library.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS triggers (id TEXT PRIMARY KEY, task_id TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS trigger_events (trigger_id TEXT, event_id TEXT, state TEXT, data TEXT,
                    PRIMARY KEY(trigger_id, event_id));
            """)

    def sources(self):
        sources = self.library.cli.load_config(self.library.config_file).get("poll_sources", {})
        if not isinstance(sources, dict):
            raise BridgeError("poll_sources must be a configuration object")
        return sources

    def source_names(self):
        return [{"id": name, "label": source.get("label", name)} for name, source in self.sources().items()
                if isinstance(source, dict) and source.get("read_only") is True]

    def list(self):
        with self.library.db() as db:
            rows = [json.loads(row["data"]) for row in db.execute("SELECT data FROM triggers ORDER BY rowid")]
            for row in rows:
                row["revision"] = revision({k: v for k, v in row.items() if k not in ("last_poll", "next_poll", "error", "initialized", "candidates")})
                row["pending"] = db.execute("SELECT count(*) FROM trigger_events WHERE trigger_id=? AND state='pending'", (row["id"],)).fetchone()[0]
                row.pop("candidates", None)
                row.pop("source_signature", None)
        return rows

    def save(self, data, *, allow_write=True, allow_schedule=True):
        task_id = identifier(data.get("task_id"))
        kind = data.get("kind")
        if kind not in ("folder", "mcp"):
            raise BridgeError("Choose a folder or MCP trigger")
        enabled, interval = data.get("enabled", False), data.get("poll_seconds", 60)
        if type(enabled) is not bool or type(interval) is not int or not 30 <= interval <= 3600:
            raise BridgeError("Poll interval must be 30–3600 seconds")
        if enabled and not allow_schedule:
            raise BridgeError("Start MCP with --allow-schedule to enable event triggers")
        source = text(data.get("source"), "Trigger source", 2000)
        pattern = text(data.get("pattern", "*"), "File pattern", 100)
        if "/" in pattern or "\\" in pattern:
            raise BridgeError("Use a filename pattern such as *.md")
        key = identifier(data["id"]) if data.get("id") else uuid.uuid4().hex
        with self.library.db() as db:
            task = self.library._row(db, "tasks", task_id)
            agent = self.library._row(db, "agents", task["agent_id"])
        if agent["write"] and not allow_write:
            raise BridgeError("This agent requires write access")
        signature = None
        if kind == "folder":
            path = safe_path(Path(agent["cwd"]), source)
            if not path.is_dir():
                raise BridgeError("Watched folder must exist inside the agent workspace")
            source = str(path)
        else:
            config = self.sources().get(source)
            if not isinstance(config, dict) or config.get("read_only") is not True:
                raise BridgeError("Select a locally configured read-only MCP poll source")
            signature = revision(config)
        row = {"id": key, "task_id": task_id, "agent_id": agent["id"], "kind": kind, "source": source,
               "pattern": pattern, "enabled": enabled, "poll_seconds": interval, "initialized": False,
               "next_poll": 0, "last_poll": None, "error": None, "source_signature": signature,
               "agent_signature": revision({k: agent[k] for k in ("cwd", "write", "target_signature", "model", "effort")})}
        with self.library.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if data.get("id"):
                old = next((r for r in self.list() if r["id"] == key), None)
                if not old or old["task_id"] != task_id or old["revision"] != data.get("revision"):
                    raise BridgeError("Trigger changed. Reload before saving.")
                # Preserve history on an enable/disable edit; source changes create a fresh baseline.
                current = self.library._row(db, "triggers", key)
                if all(current.get(k) == row[k] for k in ("source", "kind", "pattern", "source_signature", "agent_signature")):
                    for k in ("initialized", "candidates"):
                        if k in current:
                            row[k] = current[k]
                else:
                    db.execute("DELETE FROM trigger_events WHERE trigger_id=?", (key,))
            db.execute("INSERT OR REPLACE INTO triggers VALUES (?, ?, ?)", (key, task_id, json.dumps(row)))
        return next(r for r in self.list() if r["id"] == key)

    def items(self, trigger, agent, now):
        if trigger["kind"] == "folder":
            folder = safe_path(Path(agent["cwd"]), trigger["source"])
            if not folder.is_dir():
                raise BridgeError("Watched folder is unavailable")
            items, candidates = [], {}
            for file in folder.iterdir():
                if not fnmatch.fnmatch(file.name, trigger["pattern"]) or not file.is_file() or file.is_symlink():
                    continue
                if len(candidates) >= 10000:
                    raise BridgeError("Watched folder exceeds 10,000 matching files; choose a narrower pattern")
                stat = file.stat()
                event_id = revision([str(file), stat.st_size, stat.st_mtime_ns])
                candidates[event_id] = trigger.get("candidates", {}).get(event_id, now)
                if not trigger["initialized"] or now - candidates[event_id] >= 2:
                    items.append({"id": event_id, "file": str(file), "name": file.name})
            trigger["candidates"] = candidates
            return items
        source = self.sources().get(trigger["source"])
        if not isinstance(source, dict) or revision(source) != trigger["source_signature"]:
            raise BridgeError("MCP source changed; save the trigger again to authorize it")
        command = source.get("command")
        if not isinstance(command, list) or not command or not all(isinstance(s, str) and s and "\0" not in s for s in command):
            raise BridgeError("MCP poll source needs an executable argument list")
        tool = text(source.get("tool"), "MCP tool", 200)
        arguments = source.get("arguments", {})
        if not isinstance(arguments, dict):
            raise BridgeError("MCP tool arguments must be an object")
        cwd = Path(source.get("cwd", self.library.config_file.parent)).expanduser().resolve()
        with PollClient(command, cwd, self.library.cli.terminate) as rpc:
            cursor, found = None, None
            for _ in range(25):
                page = rpc.request("tools/list", {"cursor": cursor} if cursor else {})
                found = next((r for r in page.get("tools", []) if r.get("name") == tool), None)
                if found or not page.get("nextCursor"):
                    break
                cursor = page["nextCursor"]
            if not found:
                raise BridgeError("Configured MCP polling tool is unavailable")
            if found.get("annotations", {}).get("destructiveHint") is True:
                raise BridgeError("An MCP polling tool cannot be marked destructive")
            result = rpc.request("tools/call", {"name": tool, "arguments": arguments})
            if result.get("isError"):
                raise BridgeError("MCP polling tool failed; check its access and filter")
            value = result.get("structuredContent")
            if value is None:
                texts = [r.get("text", "") for r in result.get("content", []) if r.get("type") == "text"]
                if len(texts) != 1:
                    raise BridgeError("MCP poller needs structuredContent or one JSON text result")
                value = json.loads(texts[0])
        values = field(value, source.get("items_path", ""))
        if not isinstance(values, list) or len(values) > 1000:
            raise BridgeError("MCP poll source must return a list of at most 1,000 items")
        items = []
        for value in values:
            key = field(value, source.get("id_field", "id"))
            if not isinstance(key, (str, int)) or isinstance(key, bool) or not str(key) or len(str(key)) > 500:
                raise BridgeError("MCP event IDs must be stable nonempty strings or integers")
            # Send only configured short context fields, never entire tool responses or credentials.
            event = {"id": str(key), "source": trigger["source"]}
            for output, setting in (("text", "text_field"), ("url", "url_field")):
                if source.get(setting):
                    event[output] = str(field(value, source[setting]))[:2000]
            items.append(event)
        return items

    def poll(self, now=None):
        now = time.time() if now is None else now
        with self.library.db() as db:
            triggers = [json.loads(r["data"]) for r in db.execute("SELECT data FROM triggers")]
        for trigger in triggers:
            if not trigger["enabled"] or trigger["next_poll"] > now:
                continue
            try:
                original = json.dumps(trigger, sort_keys=True)
                with self.library.db() as db:
                    agent = self.library._row(db, "agents", trigger["agent_id"])
                signature = revision({k: agent[k] for k in ("cwd", "write", "target_signature", "model", "effort")})
                if signature != trigger["agent_signature"]:
                    raise BridgeError("Agent model, workspace, or permissions changed; save the trigger again")
                items = self.items(trigger, agent, now)
                with self.library.db() as db:
                    db.execute("BEGIN IMMEDIATE")
                    current = self.library._row(db, "triggers", trigger["id"])
                    # An in-flight poll may not undo a concurrent edit or disable.
                    if json.dumps(current, sort_keys=True) != original:
                        continue
                    for item in items:
                        db.execute("INSERT OR IGNORE INTO trigger_events VALUES (?, ?, ?, ?)",
                                   (trigger["id"], hashlib.sha256(str(item["id"]).encode()).hexdigest(),
                                    "pending" if trigger["initialized"] else "baseline", json.dumps(item)))
                    pending = db.execute("SELECT event_id,data FROM trigger_events WHERE trigger_id=? AND state='pending' ORDER BY rowid LIMIT 10", (trigger["id"],)).fetchall()
                    if pending:
                        task = self.library._row(db, "tasks", trigger["task_id"])
                        try:
                            run = self.library._queue(db, task, "event", now)
                            events = [json.loads(r["data"]) for r in pending]
                            write_text(safe_path(self.library.root, f"runs/{run['id']}/EVENTS.json"), json.dumps(events))
                            run.update(trigger_id=trigger["id"], event_count=len(events))
                            db.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(run), run["id"]))
                            for event in pending:
                                db.execute("UPDATE trigger_events SET state='queued' WHERE trigger_id=? AND event_id=?", (trigger["id"], event["event_id"]))
                        except AgentBusy:
                            pass
                    trigger.update(initialized=True, last_poll=iso(now), next_poll=now + trigger["poll_seconds"], error=None)
                    db.execute("UPDATE triggers SET data=? WHERE id=?", (json.dumps(trigger), trigger["id"]))
            except Exception as exc:
                # Persist a short safe error and retry later; do not run the model on polling failure.
                with self.library.db() as db:
                    current = self.library._row(db, "triggers", trigger["id"])
                    current.update(error=str(exc) if isinstance(exc, BridgeError) else "Could not poll source (" + type(exc).__name__ + ")",
                                   last_poll=iso(now), next_poll=now + trigger["poll_seconds"])
                    db.execute("UPDATE triggers SET data=? WHERE id=?", (json.dumps(current), trigger["id"]))
