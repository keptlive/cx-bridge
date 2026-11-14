# Agent visibility in the local panel

Primary path: ask Claude or Codex to create and schedule named workers through
MCP; open the panel to understand their progress. Each agent gets a card with
its name, selected model, tasks, next runs, Run now actions, and expandable run
history. Run details retain exact Markdown inputs, a final response, generated
files, and optional agent-written summaries and ticket links. Manual creation,
editing, and schedule controls remain under Create manually and Manage agent.

Professional is the default skin: neutral surfaces, system typography, simple
monograms and restrained motion. The Appearance selector offers an optional
astrological observatory: midnight-blue surroundings,
ivory agent cards, antique-gold linework, serif headings, and engraved planetary
symbols. A compact zodiac chart provides a moment of delight without changing
the meaning of tasks or status. These motifs are decorative, not a live horoscope
or astronomical reading; agents are not assigned real zodiac signs.
System fonts, local-only navigation and the zero-dependency HTML/CSS/JavaScript
implementation are retained. Cards use a
two-column desktop grid and stack on narrow screens. Status labels carry text,
not just color; all controls have labels and visible keyboard focus. Model
choices come from the connected client, with visible loading and error states.
Background refresh updates observations without replacing unsaved form edits.
Short entrance transitions, gentle sigil/chart hover responses, and expandable
run details add motion without continuous animation. Reduced-motion preferences
disable animations, transitions, and programmatic smooth scrolling.

## Skins and refinement brief — November 13, 2026

The shared layout and behavior are independent of skin selection. Professional
ships as the default; Celestial loads one optional stylesheet. A local selector
remembers the choice and switches without replacing forms or agent state. New
skins need only a CSS file and one registry entry. See [themes.md](themes.md).

Audience: people who ask Claude or Codex to build and schedule agents, then visit
the panel to inspect work. Success remains finding an agent, its schedule, and a
past output quickly. Preserve every navigation path and control from the card
workspace; change visual presentation only.

Professional thesis: a neutral working surface with clear labels and predictable
controls. Optional Celestial thesis: an intimate observatory whose engraved
details bring quiet delight while readable ivory charts keep work inspectable.

Use Georgia for display/card headings, the existing system sans for controls and
metadata, and monospace for literal Markdown. Midnight #111c2c is the surrounding
surface; ivory #fffcf5 is the reading surface; gold #c5a777 marks celestial details.
Gold is not a status signal. Success, pending and failure retain explicit text.
The astrological wheel and planetary seals are native SVG/CSS/text, with no
remote assets, new dependencies or model calls. On narrow screens the chart
shrinks to a secondary ornament while names, task controls and output folds
retain their order. Reduced motion removes entrance/hover animation.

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
