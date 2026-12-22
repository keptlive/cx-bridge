# Named agents and background tasks

CX Bridge can manage named Codex workers from its local panel or Claude Code.
Choose a model from the selected Codex profile's `model/list` catalog, including
Terra when that profile reports it. The bridge uses that client's existing
sign-in and does not copy credentials. A catalog entry is not proof of a
successful inference request; a provider rejection is recorded as a failed run,
without silently substituting another model.

## Use from Claude Code

Connect the bridge's stdio MCP server in the same environment as its config:

```sh
claude mcp add --scope user cx-bridge -- cx-bridge --config /absolute/path/config.json mcp --identity claude --allow-schedule
```

Add `--allow-write` to the server command only when the user wants workers that
can edit their workspace. A read-only MCP client cannot edit a writable agent,
run its tasks, or enable its schedules. `--allow-schedule` separately permits
explicitly requested automatic schedules; it does not authorize the main agent
to invent recurring work. No changes to Claude's own model or account are made.

Tools:

For file arrivals and new Jira/Slack items, see [event triggers](triggers.md).
Polls do not consume model tokens; only new events launch a worker task.

| Tool | Purpose |
| --- | --- |
| `bridge_models` | Read the chosen Codex profile's models and effort choices |
| `bridge_agents` | Read named agents, Markdown files, tasks, schedules, and runs |
| `bridge_agent_save` | Create or rename an agent; select model, workspace, permissions, and instructions |
| `bridge_task_save` | Create/edit a task's Markdown, first run, repeat interval, and enabled state |
| `bridge_agent_run` | Queue a defined task and return its run ID |
| `bridge_agent_result` | Read status, exact input snapshots, report, and generated file inventory |

For example, ask Claude to create an agent called “Release reviewer,” select
Terra from `bridge_models`, write its instructions, and define a task called
“Review today's changes.” Ask it to run once, or explicitly specify the first
run and recurrence. It can inspect completion using the returned run ID.
Existing definitions include a `revision` token; send it back on edits so the
bridge detects another editor's changes.

## Markdown and outputs

Each agent has a real `AGENT.md` and each task has a real `.md` file under
`<jobs_dir>/agent-library/`. The panel shows their paths and contents. They can
also be edited in a local editor. Saving a stale panel or MCP edit is rejected.
Each queued run freezes both Markdown inputs and its selected model, client,
workspace, and permissions. Changing instructions does not change an already
queued run.

Each run retains its final `RESULT.md` and exact Markdown input snapshots.
Task deliverables go under `.cx-bridge/outputs/<agent-id>/<run-id>/` in the
workspace. Read-only workers return a report; the bridge saves that report.
Workers with explicitly enabled workspace-write access can create additional
files in the output directory. The output viewer lists files there, rather
than claiming that arbitrary files elsewhere in the workspace were generated
by the task. Existing job records, activity groups, results, and events remain
available through the original commands.

## Scheduling and recovery

Saving an enabled schedule starts a separate background process. Closing the
browser or launching CLI does not stop it. The computer must remain awake;
after a restart, open the panel or run `cx-bridge scheduler start` to restart
the runner. It does not install an operating-system startup service.

Schedules support one run, every hour, every 24 hours, or every 7 days, with
an explicit timezone-aware first run. Repeats use elapsed intervals, so local
wall-clock times may change at daylight-saving transitions. After downtime,
one overdue run is queued and missed intervals are skipped. Tasks for the
same agent cannot overlap. The local runner executes queued work sequentially.

Changing an agent's model, effort, workspace, client profile, or write access
pauses its schedules for explicit review and re-enabling. A missing Markdown
file pauses the affected schedule without blocking other agents. A changed
client configuration fails an already-queued run before inference. After a
runner crash, uncertain running tasks are marked interrupted rather than
automatically re-executed; inspect the existing job before retrying.

```sh
cx-bridge scheduler status
cx-bridge scheduler start
cx-bridge scheduler stop   # finish the current task, then stop
cx-bridge agents list
cx-bridge agents models --to codex -C /path/to/workspace
cx-bridge agents save agent.json
cx-bridge agents task task.json
cx-bridge agents run TASK_ID
cx-bridge agents result RUN_ID
```

The SQLite library uses transactions for queue claims and a renewed worker
lease. Scheduling metadata is private and never belongs in source commits.
Neither starting the panel nor creating an unscheduled task initiates model
inference. Runs begin only through a Run action or an explicitly enabled
schedule. Public reporting, external messages, spending, and account changes
still require the user's explicit scope.

### Agent-written result fields

Agents can optionally end their normal final response with a `cx-report` fenced
JSON block containing `summary` and `links` (each with `label` and `url`). For
example: `{"summary":"Filed the bug","links":[{"label":"CX-42","url":"https://jira.example/browse/CX-42"}]}`.
The bridge extracts these fields into the run record without another model pass,
tool call, or file write. The short schema is supplied once per run, not installed
in the agent's permanent Markdown instructions. Ordinary final responses continue
to work. Malformed metadata is ignored, the original response is retained, and
only HTTP(S) links without embedded credentials become clickable. Links are
agent-reported; they are never fetched automatically. Posting to Jira still needs
the task's explicit authorization and the client's existing connector access.

Model discovery follows the [Codex app-server model catalog](https://learn.chatgpt.com/docs/app-server#list-models-modellist).
