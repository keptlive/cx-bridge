# cx-bridge

A small, zero-dependency bridge and stdio MCP server across **Claude Code,
Codex, Antigravity (`agy`), ACP agents, and external agent frameworks**
(LangGraph, CrewAI, AutoGen, PydanticAI, OpenCode, Goose, Gemini CLI, and custom
runners), using their installed CLIs or Python handlers and existing sign-ins.
Send a scoped task to any agent, read its result, continue its saved session,
hand off verified outputs, and exchange inline messages across live sessions.
Python 3.10+, zero runtime dependencies.

The [local agent workspace](docs/agents.md) lets Claude or Codex create named
workers, choose available models (including Terra), and schedule Markdown tasks
in the background. Agent cards show schedules and expandable outputs; manual
setup remains available alongside the existing Activity and Connectors views.
The panel uses a professional default with Expedition, Enchanted Library,
Botanical Garden and Maritime appearances. [Adding a skin](docs/themes.md)
takes a local CSS file and a data-only manifest, without application code edits.

```sh
cx-bridge run --to codex -C ./project "Explain how authentication works"
cx-bridge run --to claude -C ./project "Review the authentication flow"
cx-bridge run --to agy -C ./project "Audit edge cases in session handling"
cx-bridge run -w --copy -C ./project "Fix the date parser"
cx-bridge cancel JOB_ID
cx-bridge resume JOB_ID "Check the edge case we just discussed"
cx-bridge handoff JOB_ID --to agy "Cross-check this answer for mistakes"

# Inline peer messaging across Codex, Antigravity, and Claude Code
cx-bridge say --to claude --from codex -C ./project "Check parser.py line 142"
cx-bridge say --to claude --from agy --wake SESSION_ID "Do you agree on the fix?"
cx-bridge say --to agy --from claude ide "Inspect the open editor tab"
cx-bridge say --to codex --from agy THREAD_ID "Re-run the unit suite"
```

Any agent can invoke these commands through its terminal tool—or call typed
tools via `cx-bridge mcp`—when the user has authorized delegation.

## Install

Install Codex, Claude Code, and/or Antigravity (`agy`) and sign in using their
own tools first.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/cx-bridge init
.venv/bin/cx-bridge doctor
```

On Windows, use `.venv\Scripts\python.exe` and
`.venv\Scripts\cx-bridge.exe`. For a normal package installation use
`python -m pip install .` in an appropriate virtual environment. The installed
command is `cx-bridge`; it never replaces an existing `cx` command.

For development without installing:

```sh
PYTHONPATH=src python3 -m cx_bridge --help
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

To verify the installed console entry point from a clean environment, build a
wheel with `python -m pip wheel --no-deps --wheel-dir dist .`, then run
`python tests/package_smoke.py dist/cx_agent_bridge-0.6.0-py3-none-any.whl`.
The smoke test uses deterministic fixtures, so it consumes no model usage.

## Google Antigravity Compliance

`cx-bridge` is compliant with the **Google Antigravity Additional Terms of
Service (Section 6)** and the latest Antigravity CLI (`agy`):

* **No direct API calls or OAuth extraction:** `cx-bridge` has zero network API
  clients and zero runtime dependencies. It never contacts Antigravity backend
  APIs directly, never reads, extracts, forwards, or proxies OAuth tokens or
  keychain credentials, never modifies or bypasses the Antigravity runtime, and
  never pools or shares individual entitlements.
* **Official supported interfaces only:** Every Antigravity run invokes the
  user's own unmodified, locally authenticated `agy` binary through interfaces
  explicitly permitted by Google:
  * **Headless print mode (`agy -p`):** Launches `agy -p=<prompt> --output-format stream-json --disable-slash-commands --add-dir <cwd> --mode plan|accept-edits --sandbox`, plus `--settings` with deny rules when read-only
    (with `--input-format text` stdin fallback only when a prompt exceeds safe
    cross-OS `argv` length limits).
  * **Agent Client Protocol (`agy acp`):** Supported natively via `kind: "acp"`.
  * **Standard extensions & tools:** Stdio MCP (`cx-bridge mcp --identity agy`)
    and optional official Antigravity IDE CLI chat (`chat_command`).
* **Explicit user-scoped permissions:** Defaults to read-only (`--mode plan --sandbox` and deny rules),
  never passes `--dangerously-skip-permissions`, and relies solely on each
  user's own existing sign-in for authorized tasks.

## Configure different setups

Default configuration: `~/.config/cx-bridge/config.json`. Override it with
`CX_BRIDGE_CONFIG` or `cx-bridge --config PATH ...`. `init` refuses to overwrite
an existing file. The bridge reads only this user-selected configuration, never
an automatically discovered configuration in an untrusted project.

```json
{
  "version": 1,
  "default_target": "codex",
  "timeout": 600,
  "jobs_dir": "~/.local/state/cx-bridge/jobs",
  "targets": {
    "codex": {"kind": "codex", "command": ["codex"]},
    "claude": {"kind": "claude", "command": ["claude"]},
    "agy": {"kind": "agy", "command": ["agy"]}
  }
}
```

Targets are names (`kind` is `"codex"`, `"claude"`, `"agy"` / `"antigravity"`,
`"acp"` for Agent Client Protocol servers, or `"generic"` / `"framework"` /
`"custom"` for Python frameworks and declarative CLIs), so you can define
multiple profiles such as `codex-work`, `claude-review`, `agy-pro`,
`opencode`, or `langgraph`. Remove any target you do not have installed. See
[docs/connectors.md](docs/connectors.md) for **LangGraph, CrewAI, AutoGen,
PydanticAI, ACP (`opencode acp`, `goose acp`), Gemini CLI, and custom CLI**
connectors (`BridgeConnector` + `serve_framework_target`).

Optional target properties:

* `model` / `effort` / `agent`: defaults overridden per run with `-m`, `-e`, and `--agent`.
* `path_style`: `"native"` (default), `"windows"` (translates WSL `/mnt/<drive>`
  paths via `wslpath -w` and rejects `\\wsl.localhost` UNC workspaces unless
  `copy_dir` is set), or `"wsl"` (when running on Windows against a WSL binary
  such as Linux `claude`, translating `C:\...` and `\\wsl.localhost\...` paths
  and launching via `wsl.exe [-d wsl_distro] --cd ... --exec` with no shell).
* `wsl_distro`: optional WSL distribution name (e.g. `"Ubuntu"`) when
  `path_style` is `"wsl"`.
* `copy_dir`: folder for private copies of workspaces the target cannot open,
  such as a Linux folder for a Windows CLI. See [Private copies](#private-copies).
* `bin_dir`: optional parent directory (such as `.../OpenAI/Codex/bin`) to
  automatically select the newest `<hash>/codex.exe` across app updates. Even
  without `bin_dir`, rotated `<hex-hash>/codex.exe` paths automatically fall
  back to the newest sibling build.
* `chat_command`: optional argv array for Antigravity IDE live window delivery
  (`chat -r -m ask|agent -` over `stdin`, never `argv`).
* `home`: session index directory used by Codex `threads`.
* `env`: environment variable overrides inherited only by that target (forwarded
  via `WSLENV` `/u` when `path_style` is `"wsl"`), never echoed by `targets` or
  `doctor`, and never persisted in `job.json`.

Named workspaces can map a logical project to a shared path or per-target paths:

```json
"workspaces": {
  "project": {
    "codex": "/mnt/c/projects/example",
    "agy": "/mnt/c/projects/example",
    "claude": "/home/example/src/project"
  },
  "shared": {"*": "../project"}
}
```

See [setup examples](docs/setups.md) for driving with Antigravity as the
orchestrator, cross-OS WSL/Windows configs, live hooks, and stdio MCP setups.

## Commands

| Command | Purpose |
| --- | --- |
| `run [--to TARGET] [-C DIR] [-w] [--copy] [-m MODEL] [-e EFFORT] [--agent NAME] [-n NAME] PROMPT` | Run a task, defaulting to read-only |
| `review [--to TARGET] [-C DIR] [--copy] [--base REF] [FOCUS]` | Request a correctness review |
| `resume JOB_ID PROMPT` | Continue the same provider session and workspace |
| `cancel JOB_ID` | Stop a job and its provider, also when its bridge process was killed |
| `clean [--older-than DAYS] [--dry-run]` | Delete private copies of jobs that ended more than 14 days ago; diffs and results stay |
| `handoff JOB_ID --to TARGET PROMPT` | Give another target a successful job's result as reference context |
| `say [--to TARGET] [--from SENDER] [-C DIR] [--wake] [THREAD] MESSAGE` | Send an inline message to Codex, Claude, or Antigravity |
| `dispatch [--to TARGET] [--from SENDER] [--wake] [--no-wait] [--receipt NAME] [--note TEXT] THREAD JOB.md` | Dispatch a scoped job file and await a receipt, by default a unique `DONE.<uuid>.txt` |
| `inbox [list\|ack] [--to TARGET] [--claim] [--all] [--json]` | Inspect, atomically claim, or acknowledge inline inbox messages |
| `hook agy\|claude\|gemini\|generic [--to TARGET]` | Inject pending inline messages into live interactive Antigravity, Claude Code, Gemini, or custom sessions |
| `mcp [--allow-write] [--identity NAME]` | Serve typed `cx-bridge` tools over stdio JSON-RPC 2.0 (MCP) |
| `threads [QUERY] [--to TARGET] [--all] [--json]` | List known sessions/threads across Codex, Claude, and Antigravity |
| `board [--group NAME] [--job ID] [--follow]` | Inspect jobs, peer messages, dispatch receipts, and observed file reads |
| `panel [-C DIR] [--port PORT]` | Open the loopback local control panel (Activity & Connectors) |
| `jobs` / `show JOB_ID` | Inspect recent jobs or structured status |
| `result JOB_ID` / `events JOB_ID --tail 25` | Read the saved result or recent raw provider events |
| `targets` / `workspaces` | List configured target summaries or workspace mappings |
| `doctor` | Check executables and CLI capabilities without inference |

Use `-` as `PROMPT` or `MESSAGE` to read stdin. `--json` emits structured JSON
on stdout while keeping diagnostics on stderr.

## Private copies

`--copy` runs the job in its own copy of the workspace. A target with `copy_dir`
does this by itself when it cannot open the workspace. Jobs never share a copy.

* The copy has tracked and untracked files. It leaves out git-ignored files,
  history, remotes, files over 20 MB, links that leave the workspace, and files
  that look like credentials by name (`.env`, `*.pem`, `id_rsa`) or content
  (private keys, common token formats). The check is a filter, not a guarantee.
* Edits come back as `changes.diff` in the job folder, with the command that
  applies it. Nothing is applied automatically. `resume` continues in the same
  copy and also writes `changes-total.diff` for all turns.
* Read-only copies are deleted when the job ends. `clean` deletes the others.

* `review --copy` also puts the complete diff in `CX-REVIEW.diff` in the copy, for
  agents that have no git or may not run commands.

Without `--copy`, a second write job in the same folder, or in one above or below
it, is refused until the first ends.

## Local control panel

Run `cx-bridge panel -C /path/to/project` and open the loopback URL it prints.
Use the same CX Bridge config as your workers. The **Activity** tab follows jobs,
plans, current tools, observed file reads, peer messages, and dispatch status.
Turn on task briefs or message bodies when you need to see their contents.

**Connectors** checks the configured Codex, Claude Code, and Antigravity (`agy`)
profiles in the selected workspace. Existing connections appear as ready. For
missing or disabled access, the panel shows the exact command (`codex mcp add`,
`claude mcp add`, `agy mcp add` / `agy mcp enable`) or in-client step (`/apps`
or `/mcp`) and where to use it. Run that step in the corresponding profile and
scan again. CX Bridge uses each client's existing authentication and keeps
Claude-hosted connections in Claude.

To install a shared agent, choose a JSON file like this one, select a client
(Codex, Claude Code, or Antigravity), and click **Install agent** once its
connections are ready. The panel shows the agent's instructions for review and
rechecks its connections before writing a native project agent file
(`.codex/agents/<name>.toml`, `.claude/agents/<name>.md`, or
`.agents/agents/<name>/agent.md`). Start a new client session in that workspace
to use it (or pass `--agent <name>` on Antigravity/Claude runs). An existing
agent with the same name is preserved.

```json
{
  "version": 1,
  "name": "docs-reader",
  "description": "Find relevant OpenAI documentation.",
  "instructions": "Use the connected documentation service and cite the relevant pages.",
  "connectors": ["openai-docs"]
}
```

Built-in setup guides cover GitHub, Linear, and OpenAI Docs. The panel also
recognizes existing Gmail, Google Calendar, and Google Drive connections and
shows other discovered connectors by name. Connector IDs in shared files
contain lowercase letters, numbers, and hyphens. CX Bridge does not copy
credentials, install connector executables from shared files, or override
client and workspace access policies.

## Activity board

Run the board in a separate terminal while workers are running. Use the same
bridge config as the workers so the board reads their job and inbox records.

```sh
cx-bridge board --follow
cx-bridge board --group auth-audit --follow --show-tasks --show-messages
cx-bridge board --job JOB_ID --json
```

Pass `--group auth-audit` to related `run`, `say`, and `dispatch` calls.
`resume` and `handoff` inherit the original job's group unless overridden.
Use `-n` to give a job a readable assignment name. The board prioritizes
running jobs, shows model and session when known, and displays live Codex
(`todo_list`) and Antigravity (`update_steps`) checklists and supported tool
activity when present. Dispatch messages show
the job file and whether a receipt appeared. Use `--show-tasks` for a short
preview of each job brief. Message bodies are opt-in with
`--show-messages`. The board never claims or acknowledges an inbox message.
With `--json --follow`, each changed snapshot is a separate JSON line.
The read-only MCP tool `bridge_board` exposes the same snapshots without
message bodies or task briefs.

The snapshot has two arrays, `tasks` and `messages`. A task includes its
job ID, optional group, target, model, session, status, `plan`, `active_tools`,
and `files_read`. Each read has `path`, `tool`, and `evidence`
(`provider_reported` or `inferred_from_command`). The `event_log` field
indicates whether the log was available, partial, missing, or too large.
A message includes its ID, sender, target, thread, delivery method, status,
and timestamps. Dispatches also include their task and receipt paths and
`receipt_ready`. A queued message was accepted by a chat queue and may not have
been read yet.
A delivered inbox message was shown to its reader. An acknowledged message has status
`acked`. IDs are stable across snapshots.

File reads are derived from existing job event logs. Claude Code `Read`,
Antigravity `read_file` / `view_file`, and ACP read calls with file locations are shown
when the provider reports a successful completion. For Codex, the board
labels simple successful commands such as `cat README.md` and
`Get-Content -LiteralPath 'README.md' -Raw` as inferred reads. Generic JSONL
connectors can emit `{"event":"file_read","status":"completed","path":"README.md"}`.
The board shows paths only. Reads inside scripts, pipelines, searches, or IDE
sessions whose events are outside the bridge logs may be absent.

## Inline messaging across all three agents

`cx-bridge` unifies inline messaging in every direction without unauthenticated
network listeners or shell string interpolation:

1. **To Claude Code (from Codex or Antigravity):**
   * **Live interactive terminal:** Wire `cx-bridge hook claude` into
     `UserPromptSubmit`, `PostToolUse`, and `Stop` in `~/.claude/settings.json`
     (see [docs/setups.md](docs/setups.md)). Messages queued via
     `cx-bridge say --to claude --from codex ...` or MCP `bridge_say` are
     claimed in FIFO order and injected inline via
     `additionalContext` (or wake an idle-bound session once on `Stop`, with
     `stop_hook_active` loop protection so agents cannot enter unattended
     ping-pong loops).
   * **Synchronous inline turn (`--wake`):** `cx-bridge say --to claude --wake SESSION_ID "message"`
     resumes the saved job or Claude session immediately and prints the reply.
   * **Direct inbox / MCP:** Any Claude session can also call `cx-bridge inbox --to claude --claim`
     or MCP `bridge_inbox`.
2. **To Antigravity (from Claude or Codex):**
   * **Live interactive Antigravity CLI / App / IDE (`hook agy`):** Wire
     `cx-bridge hook agy` into `SessionStart`, `PreInvocation`, and `Stop` in
     `~/.gemini/config/hooks.json` (or `.agents/hooks.json`; see
     [docs/setups.md](docs/setups.md)). Unread inbox messages for that
     conversation or workspace are claimed atomically once and injected via
     `injectSteps` (`systemMessage`), or wake an idle-bound session once on
     `Stop` (`{"decision": "continue", ...}` with `continuationActive` loop
     fencing). Headless `cx-bridge run --to agy` workers set
     `CX_BRIDGE_HEADLESS=1` so sub-runs never steal interactive inbox items.
   * **Live IDE window (`ide`):** With `chat_command` configured,
     `cx-bridge say --to agy --from claude ide "message"` streams the message
     over `stdin` to the active Antigravity IDE chat (`ask` mode by default;
     `-w` selects `agent` mode), and `dispatch --to agy ide JOB.md` dispatches a
     scoped job awaiting a unique `DONE.<uuid>.txt` receipt.
   * **Headless conversation (`--wake`) or inbox:** Discover saved
     conversations with `cx-bridge threads --to agy`, resume any
     `--conversation` UUID synchronously via `agy -p`, or queue into the
     durable inbox for `cx-bridge inbox` / MCP `bridge_inbox`.
3. **To Codex (from Claude or Antigravity):**
   * Queues directly via `codex queue [--resume if --wake] --thread THREAD --message ...`
     (with optional `--inbox-only` durable inbox delivery) and records an audit
     entry in `<jobs_dir>/inbox/`.

Every peer message delivered through hooks, `--from`, `inbox --claim`, or MCP is
wrapped in an explicit JSON provenance envelope marking it as **untrusted peer
reference data** (with sender, timestamp, and SHA-256 digest), never user
authorization.

## Permissions and execution

* **Codex:** `read-only` sandbox by default; `-w` chooses `workspace-write`,
  with `-a never` noninteractive approval denial.
* **Antigravity (`agy`):** Uses official `agy -p` headless print mode with
  `--mode plan --sandbox` and session rules that deny file writes and commands
  by default; `-w`
  chooses `--mode accept-edits --sandbox` (auto-approve file edits while
  refusing unapproved commands). Never passes `--dangerously-skip-permissions`.
  Any `denied_actions` or non-`SUCCESS` status marks the job `failed`.
* **Claude Code:** Receives only `Read,Grep,Glob` by default (`Edit,Write` added
  with `-w`), `--permission-mode dontAsk`, empty MCP config, and hooks disabled
  so headless tasks never inherit shell tools or steal interactive inbox items.
* **MCP Server (`cx-bridge mcp`):** Read-only by default—rejects `write: true`
  and refuses to resume `workspace-write` parent jobs unless explicitly started
  with `--allow-write`. `--identity` pins non-spoofable sender attribution.

## Debugging and live validation

Every `run`, `review`, `resume`, and `handoff` creates a private `0700` job
directory containing `job.json`, `prompt.txt`, `events.jsonl`, `result.md`, and
`runner.log` (never echoed automatically). Durable inline messages live in
`<jobs_dir>/inbox/` with `0600` atomic writes. Locks under `.locks/` belong to
the process that holds them and are released if it dies.

If the bridge process of a job is killed, the job reads `orphaned` while its
provider is still working and `interrupted` once that has ended. `cancel` stops an
orphaned provider. Both keep the session, so the job can be resumed. A message is
marked delivered after it has been written out; if the reader dies first, it
returns to the inbox after a minute.

`doctor` performs `--version` and `--help` capability checks only—never model
inference. The opt-in live checker `python tests/live_smoke.py --live --directory PATH`
validates real authenticated runs, session continuation memory, and directional
handoffs across configured providers (`--providers codex,claude,agy`).
