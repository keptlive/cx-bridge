"""MCP discovery fixture. No inference or network."""
import json
from pathlib import Path
import runpy
import sys

sys.stdout.reconfigure(encoding="utf-8")

kind, *args = sys.argv[1:]
if args == ["mcp", "list", "--json"]:
    print(json.dumps([
        {"name": "docs-work", "enabled": True, "transport": {
            "url": "https://developers.openai.com/mcp", "http_headers": {"Authorization": "FIXTURE TOKEN"},
        }},
        {"name": "linear", "enabled": True, "transport": {"url": "https://mcp.linear.app/mcp/readonly"}},
    ]))
elif args == ["mcp", "list"]:
    if kind == "agy":
        print("NAME         TYPE   STATUS    COMMAND/URL")
        print("docs-agy     http   enabled   https://developers.openai.com/mcp")
        print("linear-agy   http   disabled  https://mcp.linear.app/mcp/readonly")
        print("private-agy  stdio  enabled   node /tmp/secret.js FIXTURE TOKEN")
    else:
        print("claude.ai Gmail: https://proxy.invalid/mcp?secret=FIXTURE - ✔ Connected")
        print("linear-work: https://mcp.linear.app/mcp/readonly - ! Needs authentication")
        print("private: command FIXTURE TOKEN - ✘ Failed to connect — FIXTURE TOKEN")
elif args == ["app-server"]:
    for line in sys.stdin:
        request = json.loads(line)
        outputs = {
            "initialize": {},
            "app/installed": {"apps": [{"runtimeName": "Google Drive", "callable": True}]},
            "mcpServerStatus/list": {"data": [
                {"name": "docs-work", "authStatus": "unsupported", "serverCapabilities": {},
                 "tools": {"search": {"description": "FIXTURE TOKEN"}}},
                {"name": "linear", "authStatus": "notLoggedIn", "toolsError": "FIXTURE TOKEN", "tools": {}},
            ]},
            "model/list": {"data": [
                {"model": "fixture-terra", "displayName": "Terra (test fixture)", "isDefault": True,
                 "defaultReasoningEffort": "medium", "supportedReasoningEfforts": [{"reasoningEffort": "medium"}, {"reasoningEffort": "high"}]},
                {"model": "fixture-sol", "displayName": "Sol (test fixture)", "supportedReasoningEfforts": []},
                {"model": "fixture-hidden", "displayName": "Hidden", "hidden": True},
            ], "nextCursor": None},
        }
        if "id" in request:
            print(json.dumps({"id": request["id"], "result": outputs[request["method"]]}), flush=True)
elif "exec" in args:
    sys.argv = [str(Path(__file__).with_name("fake_agent.py")), kind, *args]
    runpy.run_path(sys.argv[0], run_name="__main__")
else:
    sys.exit(2)
