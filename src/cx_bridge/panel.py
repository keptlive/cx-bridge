"""Loopback-only control panel for a local CX Bridge installation."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import base64
import mimetypes
from pathlib import Path
import secrets
import re
import sys
import threading
from urllib.parse import parse_qs, urlsplit

from .activity import board
from .agents import AgentLibrary
from .connector_setup import MAX_PACKAGE, install_agent, read_package, scan, setup_steps
from .inbox import BridgeError

ASSETS = Path(__file__).with_name("panel_assets")
ROUTES = {"/": "index.html", "/panel.css": "panel.css", "/panel.js": "panel.js"}
ROUTES["/agents.js"] = "agents.js"
ROUTES["/themes.js"] = "themes.js"
MAX_REQUEST = MAX_PACKAGE * 6 + 1024


def theme_asset_path(name):
    if not isinstance(name, str) or not re.fullmatch(r"theme-[a-z0-9-]+\.(css|svg)", name):
        return None
    path = ASSETS / name
    return path if path.is_file() and path.resolve().parent == ASSETS.resolve() else None


def theme_catalog():
    """Discover data-only skins without adding routes or executable registry code."""
    themes, unavailable = [], []
    for path in sorted(ASSETS.glob("theme-*.json")):
        try:
            if path.resolve().parent != ASSETS.resolve() or path.stat().st_size > 16384:
                raise ValueError()
            raw = json.loads(path.read_text(encoding="utf-8"))
            key = path.stem.removeprefix("theme-")
            if (not re.fullmatch(r"[a-z0-9-]+", key) or key in ("professional", "celestial")
                    or not isinstance(raw, dict) or raw.get("id") != key or raw.get("template_version", 1) != 1):
                raise ValueError()
            skin = {"id": key, "css": "/theme-" + key + ".css"}
            if theme_asset_path(skin["css"][1:]) is None:
                raise ValueError()
            for field, fallback in (("label", key), ("eyebrow", "WORKSPACE"), ("title", "Agents"),
                                    ("accent", ""), ("mark", "CX"), ("description", "")):
                value = raw.get(field, fallback)
                if not isinstance(value, str) or len(value) > 300 or "\0" in value:
                    raise ValueError()
                skin[field] = value
            for field, values, fallback in (
                    ("layout", ("balanced", "compact", "editorial"), "balanced"),
                    ("emblemTreatment", ("tile", "stamp", "medallion"), "tile"),
                    ("cardEdge", ("none", "rule", "spine"), "none"),
                    ("artMotion", ("none", "hover"), "none")):
                skin[field] = raw.get(field, fallback)
                if skin[field] not in values:
                    raise ValueError()
            def asset(value):
                if not isinstance(value, str) or not value.startswith(f"theme-{key}-") or not value.endswith(".svg") or theme_asset_path(value) is None:
                    raise ValueError()
                return "/" + value
            skin["illustration"] = asset(raw["illustration"]) if raw.get("illustration") else None
            emblems = raw.get("emblems", [])
            if not isinstance(emblems, list) or len(emblems) > 8:
                raise ValueError()
            skin["emblems"] = []
            for emblem in emblems:
                if not isinstance(emblem, dict) or not isinstance(emblem.get("label"), str) or len(emblem["label"]) > 80:
                    raise ValueError()
                skin["emblems"].append({"src": asset(emblem.get("src")), "label": emblem["label"]})
            order = raw.get("order", 100)
            skin["order"] = order if type(order) is int and 0 <= order <= 999 else 100
            themes.append(skin)
        except (OSError, ValueError, TypeError, KeyError):
            unavailable.append(path.name)
    return {"themes": sorted(themes, key=lambda row: (row["order"], row["label"])), "unavailable": unavailable}


class Panel:
    def __init__(self, cli, config, cwd, config_file=None):
        self.cli, self.config, self.cwd = cli, config, cwd
        self.root = cli.jobs_root(config)
        self.activity_cache = {}
        self.activity_lock = threading.Lock()
        self.scan_lock = threading.Lock()
        self.token = secrets.token_urlsafe(32)
        self.config_file = config_file

    def library(self):
        if self.config_file is None:
            raise BridgeError("Open the panel with a saved bridge configuration")
        return AgentLibrary(self.cli, self.config_file)

    def path_for(self, workspace, target):
        if not workspace:
            return self.cwd
        paths = self.config["workspaces"].get(workspace)
        if paths is None:
            raise BridgeError("Unknown workspace")
        path = paths.get(target, paths.get("*"))
        return Path(path).resolve() if path and Path(path).is_dir() else None

    def scan_workspace(self, workspace, target=None):
        config = self.config
        if target is not None:
            if target not in config["targets"] or config["targets"][target]["kind"] not in ("codex", "claude", "agy"):
                raise BridgeError("Select a Codex, Claude Code, or Antigravity profile")
            config = {**config, "targets": {target: config["targets"][target]}}
        paths = {name: self.path_for(workspace, name) for name in config["targets"]}
        if not self.scan_lock.acquire(blocking=False):
            raise BridgeError("A connector scan is already running. Try again when it finishes.")
        try:
            return scan(self.cli, config, paths)
        finally:
            self.scan_lock.release()

    def activity(self, query):
        def first(key):
            return query.get(key, [None])[0]

        job = self.cli.find_job(self.root, first("job")) if first("job") else None
        with self.activity_lock:
            return board(
                self.root, self.cli.refresh_record, job_file=job, target=first("target"),
                group=first("group"), limit=50, show_tasks=first("briefs") == "1",
                show_messages=first("messages") == "1", cache=self.activity_cache,
            )

    def get(self, route, query):
        if route == "/api/settings":
            return {"targets": self.cli.summarize_targets(self.config),
                    "workspaces": list(self.config["workspaces"]), "cwd": str(self.cwd)}
        if route == "/api/activity":
            return self.activity(query)
        if route == "/api/library":
            return self.library().overview()
        if route == "/api/library/sources":
            return {"sources": self.library().triggers().source_names()}
        if route == "/api/library/result":
            return self.library().run_detail(query.get("id", [None])[0])
        if route == "/api/library/output":
            file = self.library().output_file(query.get("id", [None])[0], query.get("path", [None])[0])
            if file.stat().st_size > 20 * 1024 * 1024:
                raise BridgeError("This output exceeds the 20 MiB download limit; open its workspace path")
            return {"name": file.name, "data": base64.b64encode(file.read_bytes()).decode("ascii")}
        return None

    def post(self, route, payload):
        if route.startswith("/api/library/") or route == "/api/models" or route == "/api/scheduler":
            library = self.library()
            if route == "/api/models":
                return {"models": library.models(payload.get("target"), payload.get("cwd"))}
            if route == "/api/library/agent":
                return library.save_agent(payload)
            if route == "/api/library/task":
                result = library.save_task(payload)
                if result["enabled"]:
                    library.start_worker()
                return result
            if route == "/api/library/run":
                library.start_worker()
                return library.queue_run(payload.get("task_id"))
            if route == "/api/library/trigger":
                result = library.triggers().save(payload)
                if result["enabled"]:
                    library.start_worker()
                return result
            if route == "/api/scheduler":
                if payload.get("action") == "start":
                    return library.start_worker()
                if payload.get("action") == "stop":
                    library.stop_worker()
                    return library.worker_status()
                raise BridgeError("Choose start or stop")
            return None
        if route not in ("/api/connectors", "/api/agents"):
            return None
        workspace = payload.get("workspace", "")
        if not isinstance(workspace, str):
            raise BridgeError("Select a workspace")
        if route == "/api/connectors":
            package = read_package(payload["package"]) if "package" in payload else None
            report = self.scan_workspace(workspace)
            requested = package["connectors"] if package else []
            return {"profiles": report,
                    "steps": setup_steps(report, requested) if not package or requested else [],
                    "agent": {k: package[k] for k in ("name", "description", "instructions", "connectors")} if package else None}
        package = read_package(payload.get("package"))
        target = payload.get("target")
        if not isinstance(target, str):
            raise BridgeError("Select a Codex, Claude Code, or Antigravity profile")
        cwd = self.path_for(workspace, target)
        if cwd is None:
            raise BridgeError("The selected profile has no directory in this workspace")
        profile = self.scan_workspace(workspace, target)[0]
        path = install_agent(package, profile, cwd)
        return {"path": path, "workspace": str(cwd), "provider": profile["provider"]}


class PanelHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def respond(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, value):
        self.respond(status, json.dumps(value, ensure_ascii=True).encode(), "application/json; charset=utf-8")

    def handle_request(self, post=False):
        self.connection.settimeout(10)
        panel = self.server.panel
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != host or self.headers.get("Origin") not in (None, f"http://{host}"):
            self.send_json(403, {"error": "Open the panel at its local address"})
            return
        try:
            url = urlsplit(self.path)
            if not post and url.path == "/themes.json":
                self.send_json(200, theme_catalog())
                return
            theme_asset = url.path[1:] if re.fullmatch(r"/theme-[a-z0-9-]+\.(css|svg)", url.path) else None
            if theme_asset:
                if theme_asset_path(theme_asset) is None:
                    self.send_json(404, {"error": "Theme not found"})
                    return
            if not post and (url.path in ROUTES or theme_asset):
                asset = ROUTES.get(url.path, theme_asset)
                data = (ASSETS / asset).read_bytes()
                if url.path == "/":
                    data = data.replace(b"__PANEL_TOKEN__", panel.token.encode())
                mime = mimetypes.guess_type(asset)[0] or "text/plain"
                self.respond(200, data, mime + "; charset=utf-8")
                return
            token = self.headers.get("X-CX-Panel", "")
            if not secrets.compare_digest(token.encode(), panel.token.encode()):
                self.send_json(403, {"error": "Reload the control panel"})
                return
            if post:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= MAX_REQUEST or self.headers.get_content_type() != "application/json":
                    raise BridgeError("Send a JSON request within the size limit")
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict):
                    raise BridgeError("Expected a JSON object")
                result = panel.post(url.path, payload)
            else:
                result = panel.get(url.path, parse_qs(url.query, max_num_fields=8))
            self.send_json(404 if result is None else 200, result if result is not None else {"error": "Page not found"})
        except BridgeError as exc:
            self.send_json(400, {"error": str(exc)})
        except (ValueError, TypeError, RecursionError):
            self.send_json(400, {"error": "Invalid panel request"})
        except (ConnectionError, TimeoutError):
            return
        except OSError:
            self.send_json(500, {"error": "Could not read or write the local bridge files"})

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request(post=True)


def run_panel(cli, cfg, args):
    cwd = Path(args.cwd or Path.cwd()).expanduser().resolve()
    if not cwd.is_dir():
        raise BridgeError("Panel workspace does not exist")
    with ThreadingHTTPServer(("127.0.0.1", args.port), PanelHandler) as server:
        server.panel = Panel(cli, cfg, cwd, args.config)
        library = server.panel.library()
        overview = library.overview()
        if (any(t["enabled"] for a in overview["agents"] for t in a["tasks"])
                or any(t["enabled"] for t in overview["triggers"])
                or any(r["state"] == "queued" for r in overview["runs"])):
            library.start_worker()
        print(f"CX Bridge control panel: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Panel closed", file=sys.stderr)
    return 0
