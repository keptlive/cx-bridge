# Agent visibility in the local panel

Primary path: ask Claude or Codex to create and schedule named workers through
MCP; open the panel to understand their progress. Each agent gets a card with
its name, selected model, tasks, next runs, Run now actions, and expandable run
history. Run details retain exact Markdown inputs, a final response, generated
files, and optional agent-written summaries and ticket links. Manual creation,
editing, and schedule controls remain under Create manually and Manage agent.

Following the requested whimsical direction, warm paper, purple ink, pastel
cards, and small CSS character portraits replace the original navy palette.
System fonts, local-only navigation and the zero-dependency HTML/CSS/JavaScript
implementation are retained. Cards use a
two-column desktop grid and stack on narrow screens. Status labels carry text,
not just color; all controls have labels and visible keyboard focus. Model
choices come from the connected client, with visible loading and error states.
Background refresh updates observations without replacing unsaved form edits.
Short entrance transitions, gentle card/portrait hover responses, and expandable
run details add motion without continuous animation. Reduced-motion preferences
disable animations, transitions, and programmatic smooth scrolling.

## Preservation baseline

Before changes, Activity exposed target/group filters, task/message visibility,
live refresh, job focus, plans, sessions, observed file reads, and peer messages.
Connectors exposed workspace selection, scans, per-provider connection states,
setup commands with copy controls, shared-agent JSON upload and preview, native
destination selection, and installation. These routes, controls, and functions
are retained. The existing `/api/agents` shared-agent installation route is
unchanged; named workers use the separate `/api/library/*` routes.

## Verification

Deterministic fixture clients exercise model discovery, agent/task persistence,
background execution, scoped file downloads, and the existing Activity and
Connectors APIs. HTTP tests check tokens, origins, malformed requests, and CSP.
Browser checks cover creation, saved Markdown, task execution, card history,
manual editing, errors, keyboard controls, and narrow layouts. Fixtures are
identified as fixtures; they do not constitute live provider inference.
