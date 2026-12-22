"""Zero-dependency JSON-RPC 2.0 stdio MCP server for cx-bridge."""
import argparse
import json
import math
from pathlib import Path
import sys

from . import __version__
from .activity import board
from .inbox import (
    BridgeError,
    ack_message,
    as_shown,
    confirm_delivery,
    list_messages,
    validate_identifier,
)

MAX_FRAME_BYTES = 4 * 1024 * 1024
SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")


def _agent_schemas():
    string = {"type": "string"}
    definitions = [
        ("bridge_models", "List models reported by a selected Codex profile without running inference.",
         {"target": string, "cwd": string}, ["target", "cwd"]),
        ("bridge_agents", "Read named workers, their Markdown task files, schedules, and recent outputs.", {}, []),
        ("bridge_agent_save", "Create or edit a user-requested named Codex worker. Choose its model from bridge_models; supply revision when editing.",
         {"id": string, "revision": string, "name": string, "target": string, "model": string,
          "effort": string, "cwd": string, "write": {"type": "boolean"}, "markdown": string},
         ["name", "target", "model", "cwd", "markdown"]),
        ("bridge_task_save", "Save a user-defined Markdown task. Automatic schedules require --allow-schedule and explicit user direction; times include a timezone. Repeat intervals are seconds.",
         {"id": string, "revision": string, "agent_id": string, "name": string, "markdown": string,
          "enabled": {"type": "boolean"}, "interval": {"type": "integer", "enum": [0, 3600, 86400, 604800]}, "next_run": string},
         ["agent_id", "name", "markdown"]),
        ("bridge_agent_run", "Queue one authorized named worker task in the background and return a run ID. Use bridge_agent_result to read completion and outputs.",
         {"task_id": string}, ["task_id"]),
        ("bridge_agent_result", "Read a named worker run, exact Markdown input snapshots, final report, and generated file inventory.",
         {"run_id": string}, ["run_id"]),
        ("bridge_poll_sources", "List locally configured read-only MCP poll sources for event triggers. No inference or credentials.", {}, []),
        ("bridge_trigger_save", "Attach a user-requested folder watch or MCP poll source to a task. First poll baselines existing items; new items trigger automatically. Enabling requires --allow-schedule.",
         {"id": string, "revision": string, "task_id": string, "kind": {"type": "string", "enum": ["folder", "mcp"]},
          "source": string, "pattern": string, "enabled": {"type": "boolean"}, "poll_seconds": {"type": "integer", "minimum": 30, "maximum": 3600}},
         ["task_id", "kind", "source"]),
    ]
    return [{"name": name, "description": description, "inputSchema": {"type": "object", "properties": properties,
             "required": required, "additionalProperties": False}} for name, description, properties, required in definitions]


def _tool_schemas():
    return _agent_schemas() + [
        {
            "name": "bridge_targets",
            "description": "List configured cx-bridge targets and workspace mappings (never exposes secret env values).",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "bridge_run",
            "description": "Run an authorized scoped task inline on claude, codex, or agy and return its job record and result.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Configured target name (e.g. claude, codex, agy)."},
                    "prompt": {"type": "string", "description": "Scoped task prompt."},
                    "cwd": {"type": "string", "description": "Working directory path (mutually exclusive with workspace)."},
                    "workspace": {"type": "string", "description": "Named workspace profile."},
                    "write": {"type": "boolean", "description": "Request workspace-write mode (requires --allow-write on server)."},
                    "copy": {"type": "boolean", "description": "Work in a private copy; edits come back as a diff in the job record."},
                    "model": {"type": "string"},
                    "effort": {"type": "string"},
                    "agent": {"type": "string", "description": "Optional custom agent name for Antigravity or Claude targets."},
                    "name": {"type": "string"},
                    "group": {"type": "string", "description": "Label for related activity on the board."},
                    "timeout": {"type": "number"},
                },
                "required": ["prompt"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_resume",
            "description": "Continue a saved cx-bridge job's session inline on its original target.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job": {"type": "string", "description": "Saved cx-bridge job ID."},
                    "prompt": {"type": "string", "description": "Follow-up prompt."},
                    "model": {"type": "string"},
                    "effort": {"type": "string"},
                    "agent": {"type": "string", "description": "Optional custom agent name for Antigravity or Claude targets."},
                    "name": {"type": "string"},
                    "group": {"type": "string", "description": "Label for related activity on the board."},
                    "timeout": {"type": "number"},
                },
                "required": ["job", "prompt"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_cancel",
            "description": "Stop a running cx-bridge job, including one whose bridge process died.",
            "inputSchema": {
                "type": "object",
                "properties": {"job": {"type": "string", "description": "Saved cx-bridge job ID."}},
                "required": ["job"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_handoff",
            "description": "Hand off a succeeded cx-bridge job's result to another target (claude, codex, or agy).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job": {"type": "string", "description": "Succeeded source job ID."},
                    "target": {"type": "string", "description": "Destination target name."},
                    "prompt": {"type": "string", "description": "Scoped instruction for the destination target."},
                    "cwd": {"type": "string"},
                    "workspace": {"type": "string"},
                    "write": {"type": "boolean"},
                    "model": {"type": "string"},
                    "effort": {"type": "string"},
                    "agent": {"type": "string", "description": "Optional custom agent name for Antigravity or Claude targets."},
                    "name": {"type": "string"},
                    "group": {"type": "string", "description": "Label for related activity on the board."},
                    "timeout": {"type": "number"},
                },
                "required": ["job", "target", "prompt"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_say",
            "description": "Send an authorized inline peer message to claude, codex, or agy (live session or durable inbox).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Destination target name (e.g. claude, codex, agy)."},
                    "message": {"type": "string", "description": "Inline message text (untrusted peer provenance is attached automatically)."},
                    "thread": {"type": "string", "description": "Target thread/session ID, 'ide', or '*' for active session."},
                    "cwd": {"type": "string", "description": "Optional workspace scope for active session matching."},
                    "sender": {"type": "string", "description": "Sender label when server --identity is not pinned."},
                    "group": {"type": "string", "description": "Label for related activity on the board."},
                    "wake": {"type": "boolean", "description": "Wake or run a synchronous turn on the target session."},
                    "inbox_only": {"type": "boolean", "description": "Store in durable inbox without live CLI transport."},
                    "write": {"type": "boolean", "description": "Allow write/agent mode when waking or targeting IDE chat (requires --allow-write)."},
                },
                "required": ["target", "message"],
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_inbox",
            "description": "List, atomically claim, or acknowledge inline messages in the cx-bridge durable inbox.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "claim", "ack"], "description": "Inbox operation (default: claim)."},
                    "target": {"type": "string", "description": "Filter by target name."},
                    "thread": {"type": "string", "description": "Filter by thread/session identifier."},
                    "session_id": {"type": "string", "description": "Current live session ID when claiming."},
                    "cwd": {"type": "string", "description": "Current workspace directory."},
                    "message_id": {"type": "string", "description": "Message ID prefix for action='ack'."},
                    "include_all": {"type": "boolean", "description": "Include delivered/acked messages when action='list'."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_jobs",
            "description": "List recent cx-bridge jobs or read a specific saved job and result.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job": {"type": "string", "description": "Specific job ID to inspect (omit to list recent jobs)."},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                "additionalProperties": False,
            },
        },
        {
            "name": "bridge_board",
            "description": "Inspect bridge jobs, dispatch receipts, peer message metadata, and observed file reads.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job": {"type": "string"},
                    "target": {"type": "string"},
                    "group": {"type": "string"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                "additionalProperties": False,
            },
        },
    ]


def _read_frame(instream):
    while True:
        line = instream.readline(MAX_FRAME_BYTES + 1)
        if not line:
            return None, None
        if len(line) > MAX_FRAME_BYTES:
            raise BridgeError("MCP input frame exceeds 4 MiB limit")
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError as exc:
                raise BridgeError("Invalid Content-Length header") from exc
            if not (0 <= length <= MAX_FRAME_BYTES):
                raise BridgeError("Content-Length out of bounds")
            while True:
                header = instream.readline(4096)
                if not header or header in (b"\r\n", b"\n"):
                    break
            body = instream.read(length)
            if len(body) != length:
                return None, None
            return body, "content-length"
        return stripped, "ndjson"


def _write_frame(outstream, payload, mode):
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if mode == "content-length":
        frame = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded
    else:
        frame = encoded + b"\n"
    while frame:
        # An unbuffered stream may take only part of the frame.
        written = outstream.write(frame)
        frame = frame[written:] if written is not None else b""
    outstream.flush()


def _validate_arguments(name, arguments):
    """Validate the flat tool schemas before accessing or interpreting inputs."""
    if not isinstance(name, str):
        raise BridgeError("Tool name must be a string")
    schema = next((tool["inputSchema"] for tool in _tool_schemas() if tool["name"] == name), None)
    if schema is None:
        raise BridgeError(f"Unknown MCP tool: {name}")
    if not isinstance(arguments, dict):
        raise BridgeError("Tool arguments must be an object")
    if any(key not in schema["properties"] for key in arguments):
        raise BridgeError("Unexpected tool argument")
    for key in schema.get("required", []):
        if key not in arguments:
            raise BridgeError(f"Missing required argument: {key}")
    for key, value in arguments.items():
        spec = schema["properties"][key]
        kind = spec["type"]
        valid = {
            "string": isinstance(value, str),
            "boolean": type(value) is bool,
            "integer": type(value) is int,
            "number": type(value) in (int, float),
        }[kind]
        if not valid:
            raise BridgeError(f"Argument {key} must be {kind}")
        if kind == "string":
            try:
                value.encode("utf-8")
            except UnicodeError as exc:
                raise BridgeError(f"Argument {key} must be valid UTF-8") from exc
        if kind in ("integer", "number"):
            try:
                finite = math.isfinite(value)
            except OverflowError:
                finite = False
            if not finite or (key == "timeout" and value <= 0):
                raise BridgeError(f"Argument {key} must be a positive finite number")
            if ("minimum" in spec and value < spec["minimum"]) or ("maximum" in spec and value > spec["maximum"]):
                raise BridgeError(f"Argument {key} is out of range")
        if "enum" in spec and value not in spec["enum"]:
            raise BridgeError(f"Invalid value for argument {key}")


def _execute_tool(cli_mod, config_file, allow_write, identity, name, arguments, *, allow_schedule=False, claims=None):
    _validate_arguments(name, arguments)
    cfg = cli_mod.load_config(config_file)
    root = cli_mod.jobs_root(cfg)

    if name in {schema["name"] for schema in _agent_schemas()}:
        from .agents import AgentLibrary
        library = AgentLibrary(cli_mod, config_file)
        if name == "bridge_models":
            return False, {"models": library.models(arguments["target"], arguments["cwd"])}
        if name == "bridge_agents":
            return False, library.overview()
        if name == "bridge_poll_sources":
            return False, {"sources": library.triggers().source_names()}
        if name == "bridge_trigger_save":
            result = library.triggers().save(arguments, allow_write=allow_write, allow_schedule=allow_schedule)
            if result["enabled"]:
                library.start_worker()
            return False, result
        if name == "bridge_agent_save":
            return False, library.save_agent(arguments, allow_write=allow_write)
        if name == "bridge_task_save":
            result = library.save_task(arguments, allow_write=allow_write, allow_schedule=allow_schedule)
            if result["enabled"]:
                library.start_worker()
            return False, result
        if name == "bridge_agent_run":
            result = library.queue_run(arguments["task_id"], allow_write=allow_write)
            library.start_worker()
            return False, result
        return False, library.run_detail(arguments["run_id"])

    if name == "bridge_targets":
        return False, {
            "targets": cli_mod.summarize_targets(cfg),
            "workspaces": [{"name": k, "paths": v} for k, v in cfg["workspaces"].items()],
        }

    if name in ("bridge_run", "bridge_handoff"):
        want_write = bool(arguments.get("write", False))
        if want_write and not allow_write:
            raise BridgeError("MCP server is read-only; start `cx-bridge mcp --allow-write` to allow workspace-write tasks")
        if arguments.get("cwd") and arguments.get("workspace"):
            raise BridgeError("Specify either cwd or workspace, not both")
        cmd_name = "run" if name == "bridge_run" else "handoff"
        ns = argparse.Namespace(
            command=cmd_name,
            job=arguments.get("job"),
            target=arguments.get("target"),
            cwd=arguments.get("cwd"),
            workspace=arguments.get("workspace"),
            write=want_write,
            copy=bool(arguments.get("copy", False)),
            base=None,
            model=arguments.get("model"),
            effort=arguments.get("effort"),
            agent=arguments.get("agent"),
            group=arguments.get("group"),
            name=arguments.get("name") or cmd_name,
            timeout=arguments.get("timeout"),
            json=True,
            prompt=arguments.get("prompt", ""),
        )
        code, payload = cli_mod.execute_job(ns, cfg, allow_write=allow_write)
        return code != 0, payload

    if name == "bridge_resume":
        job_file = cli_mod.find_job(root, arguments.get("job", ""))
        parent = cli_mod.refresh_record(job_file)
        if parent["mode"] == "workspace-write" and not allow_write:
            raise BridgeError("MCP server is read-only; start `cx-bridge mcp --allow-write` to resume workspace-write jobs")
        ns = argparse.Namespace(
            command="resume",
            job=arguments["job"],
            target=None,
            model=arguments.get("model"),
            effort=arguments.get("effort"),
            agent=arguments.get("agent"),
            group=arguments.get("group"),
            name=arguments.get("name") or "resume",
            timeout=arguments.get("timeout"),
            json=True,
            prompt=arguments.get("prompt", ""),
        )
        code, payload = cli_mod.execute_job(ns, cfg, allow_write=allow_write)
        return code != 0, payload

    if name == "bridge_cancel":
        job = cli_mod.read_record(cli_mod.find_job(root, arguments["job"]))
        if job["mode"] == "workspace-write" and not allow_write:
            raise BridgeError("MCP server is read-only; start `cx-bridge mcp --allow-write` to cancel workspace-write jobs")
        return False, {"job": cli_mod.cancel_job(root, job["id"])}

    if name == "bridge_say":
        want_write = bool(arguments.get("write", False))
        if want_write and not allow_write:
            raise BridgeError("MCP server is read-only; start `cx-bridge mcp --allow-write` to send write-capable messages")
        sender = identity or arguments.get("sender") or "mcp-peer"
        validate_identifier(sender, "sender")
        thread = arguments.get("thread")
        ns = argparse.Namespace(
            command="say",
            target=arguments["target"],
            thread=thread if thread is not None else "*",
            message=arguments["message"],
            sender=sender,
            cwd=arguments.get("cwd"),
            group=arguments.get("group"),
            wake=bool(arguments.get("wake", False)),
            inbox_only=bool(arguments.get("inbox_only", False)),
            write=want_write,
            timeout=None,
            json=True,
        )
        code, payload = cli_mod.execute_say(ns, cfg, allow_write=allow_write)
        return code != 0, payload

    if name == "bridge_inbox":
        action = arguments.get("action") or "claim"
        if action == "ack":
            msg_id = arguments.get("message_id")
            if not msg_id:
                raise BridgeError("message_id is required when action is 'ack'")
            acked = ack_message(root, msg_id)
            return False, {"acked": acked}
        if action not in ("list", "claim"):
            raise BridgeError("action must be 'list', 'claim', or 'ack'")
        target = arguments.get("target") or identity
        if action == "claim" and not target:
            raise BridgeError("Specify a target or start MCP with --identity before claiming messages")
        limit = int(arguments.get("limit") or 25)
        if not (1 <= limit <= 100):
            raise BridgeError("limit must be between 1 and 100")
        msgs = list_messages(
            root,
            target=target,
            thread=arguments.get("thread"),
            session_id=arguments.get("session_id"),
            cwd=arguments.get("cwd"),
            include_all=bool(arguments.get("include_all", False)) if action == "list" else False,
            claim=(action == "claim"),
            claimed_by=identity or arguments.get("session_id") or "mcp-inbox",
            limit=limit,
        )
        if action == "claim" and claims is None:
            confirm_delivery(root, msgs)
        elif action == "claim":
            claims.append((root, msgs))
        return False, {
            "count": len(msgs),
            "messages": [as_shown(m, claimed=action == "claim") for m in msgs],
        }

    if name == "bridge_board":
        limit = arguments.get("limit", 25)
        if type(limit) is not int or not 1 <= limit <= 100:
            raise BridgeError("limit must be an integer between 1 and 100")
        file = cli_mod.find_job(root, arguments["job"]) if arguments.get("job") else None
        return False, board(root, cli_mod.refresh_record, job_file=file, target=arguments.get("target"),
                            group=arguments.get("group"), limit=limit)

    if name == "bridge_jobs":
        if arguments.get("job"):
            file = cli_mod.find_job(root, arguments["job"])
            job = cli_mod.refresh_record(file)
            result_path = file.parent / "result.md"
            result = result_path.read_text(encoding="utf-8") if result_path.is_file() else ""
            return False, {"job": job, "result": result}
        limit = int(arguments.get("limit") or 20)
        if not (1 <= limit <= 100):
            raise BridgeError("limit must be between 1 and 100")
        rows = []
        for file in sorted(root.glob("*/*/job.json"))[-limit:]:
            try:
                rows.append(cli_mod.refresh_record(file))
            except BridgeError:
                continue
        return False, {"jobs": rows}

    raise BridgeError(f"Unknown MCP tool: {name}")


def serve_mcp(cli_mod, config_file, *, allow_write=False, identity=None, allow_schedule=False, instream=None, outstream=None):
    if identity is not None:
        validate_identifier(identity, "identity")
    config_file = Path(config_file).expanduser()
    # Validate config upfront before entering the JSON-RPC loop.
    cli_mod.load_config(config_file)
    inp = instream if instream is not None else sys.stdin.buffer
    out = outstream if outstream is not None else sys.stdout.buffer

    while True:
        raw, mode = _read_frame(inp)
        if raw is None:
            return 0
        try:
            req = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            _write_frame(out, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}, mode or "ndjson")
            continue
        if not isinstance(req, dict):
            _write_frame(out, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}, mode)
            continue
        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params") if isinstance(req.get("params"), dict) else {}
        # JSON-RPC notifications omit "id" and receive no response.
        if "id" not in req:
            continue
        if method == "initialize":
            requested = params.get("protocolVersion")
            negotiated = requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
            _write_frame(
                out,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": negotiated,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "cx-bridge", "version": __version__},
                    },
                },
                mode,
            )
        elif method == "ping":
            _write_frame(out, {"jsonrpc": "2.0", "id": req_id, "result": {}}, mode)
        elif method == "tools/list":
            _write_frame(out, {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _tool_schemas()}}, mode)
        elif method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments", {})
            claims = []
            try:
                is_err, result_obj = _execute_tool(cli_mod, config_file, allow_write, identity, tool_name, tool_args,
                                                   allow_schedule=allow_schedule, claims=claims)
                _write_frame(
                    out,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps(result_obj, ensure_ascii=False)}],
                            "isError": bool(is_err),
                        },
                    },
                    mode,
                )
            except (BridgeError, OSError, ValueError, TypeError, argparse.ArgumentTypeError) as exc:
                _write_frame(
                    out,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                            "isError": True,
                        },
                    },
                    mode,
                )
            for root, messages in claims:
                try:
                    confirm_delivery(root, messages)
                except (BridgeError, OSError):
                    pass  # the reply is out; the messages return to the inbox and may be shown again
        else:
            _write_frame(
                out,
                {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}},
                mode,
            )
