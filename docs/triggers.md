# Run on demand or when something happens

Every defined task has a **Run now** action on its agent card. Claude or Codex
can also call `bridge_agent_run` with the task ID. Event triggers attach to the
same saved task, so manual runs, timers, and events share its model, permissions,
Markdown inputs, and output history.

Ask your main agent to attach a trigger using `bridge_trigger_save`:

```json
{"task_id":"TASK_ID","kind":"folder","source":"transcripts","pattern":"*.md","poll_seconds":60,"enabled":true}
```

The folder must already exist within the agent's workspace. Watches are
nonrecursive and ignore symlinks. The first poll records a baseline; existing
files do not launch jobs. New or changed files must remain unchanged across
two polls before triggering. Events include file paths and names, not file
contents. The task decides what to read and what to do. Use separate triggers
for other extensions or folders.

## MCP data pollers (Jira, Slack, and other sources)

The runner can call a configured **read-only** stdio MCP tool directly. This
does not launch an LLM to check for updates. It does not reuse or export a
Claude-managed OAuth connection: the MCP source must be independently runnable
and already authenticated in the runner's environment. HTTP-only sources need
a locally configured stdio adapter. Existing data pollers can expose the same
read-only MCP interface.

Have Claude or Codex configure the user's chosen executable and read tool in
the private bridge config, under `poll_sources`. This is an explicit local
configuration step, not a tool that lets a read-only MCP client introduce
arbitrary executable commands. Example shape (replace the command and tool
with the installed connector's actual values):

```json
{
  "poll_sources": {
    "project-issues": {
      "label": "Project issues",
      "read_only": true,
      "command": ["/absolute/path/to/installed-mcp-server"],
      "tool": "actual_read_tool_name",
      "arguments": {"query": "the user-approved project/channel filter"},
      "items_path": "issues",
      "id_field": "key",
      "text_field": "fields.summary",
      "url_field": "url"
    }
  }
}
```

Only configure trusted, read-only tools. A tool explicitly marked destructive
is rejected. Credentials remain in the connector's existing environment/store;
source listings never return commands, arguments or credentials. Optional
`cwd` selects its working directory. `items_path` and field mappings use dotted
object keys; an empty `items_path` uses a root array from a JSON text result.
Results may use `structuredContent` or one JSON text content block.

For Jira use stable issue IDs/keys and a narrowly scoped recent-issue query.
For Slack use stable message IDs/timestamps and a chosen channel's history.
These are mappings to the installed connector's schema, not invented generic
Jira/Slack tool names. The query must return all new items between polls; CX
Bridge does not infer pagination or cursor arguments for arbitrary tools.
Use a sufficiently broad query window or an adapter that returns a durable
recent-event feed. A maximum of 1,000 items is accepted per poll. Never poll a
post-message or create-ticket tool.

Then Claude/Codex calls `bridge_poll_sources`, chooses the returned source ID,
and attaches it:

```json
{"task_id":"TASK_ID","kind":"mcp","source":"project-issues","poll_seconds":60,"enabled":true}
```

Both trigger creation and edits are also available through
`cx-bridge agents trigger definition.json`, or Manage agent → Tasks & schedule
in the panel. MCP enabling requires `--allow-schedule`; writable agents also
require `--allow-write`. The main agent should only create the event workflow
the user requested. Agent Markdown should define what actions it may take.

## Costs and delivery semantics

Idle checks use no model tokens. Only new event IDs queue a model run. Polls
start no more frequently than every 30–3,600 seconds (60 by default), though
slow sources can delay other sources. IDs are deduplicated durably in SQLite.
Up to ten events are batched into one run; busy agents retain pending events.
Only explicitly mapped short text/URL fields enter the prompt, keeping context
small. Raw responses and unmapped private fields are not copied into prompts.
The run retains `EVENTS.json` context separately from its Markdown inputs.

Failures appear on the agent card and retry at the next interval. Changed
source configurations or changed agent model/workspace/permissions require
saving the trigger again. Pausing a trigger stops new polling/queuing; already
queued or running work completes. After a crash, uncertain runs are marked
interrupted and are not replayed automatically. Inspect their outputs before
using Run now. Event IDs are retained, so task failures are not retried forever.
No external service subscriptions or webhooks are installed automatically.

The transport follows the [MCP stdio specification](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)
and its [tool listing and calling protocol](https://modelcontextprotocol.io/specification/2025-06-18/server/tools).
