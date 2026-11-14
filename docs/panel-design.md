# Agent visibility and skin design

Primary path: ask Claude or Codex to create and schedule named workers through
MCP; use the panel to inspect their progress. Each agent retains its name, model,
tasks, schedules, Run now actions and expandable run history. Run details expose
exact Markdown inputs, a final response, generated files and optional summaries
and ticket links. Create manually and Manage agent remain available.

Professional stays the default: neutral surfaces, system typography, monograms
and restrained motion. Four optional directions add joy without changing what
controls mean:

- Expedition: a field journal, topographic contours, forest ink, compass and trail emblems.
- Enchanted Library: parchment, burgundy bookcloth, catalog cards and engraved book/quill/key/lantern seals.
- Botanical Garden: cream specimen paper, green foliage, floral accents and leaf/blossom/bee/seedpod emblems.
- Maritime: navy and ivory, brass chart linework, ruled cards and nautical instruments.

Each direction has original local SVG art, authored type/surface hierarchy and
responsive treatment. Celestial has been removed; old preferences fall back to
Professional. Skinning is data driven and has no model cost. See
[the template contract and all eight designer recommendations](themes.md).

## Preservation baseline

Agents already exposed cards, model names, task schedules, Run now, event-watch
state and errors, expandable reports, Markdown inputs, links and downloads.
Manual setup exposed model/effort selection, instructions, schedules and triggers.
Activity exposed target/group filters, task/message visibility, refresh, job
focus, plans, sessions, observed file reads and peer messages.
Connectors exposed workspace selection, scans, per-provider connection states,
setup commands/copy, shared-agent JSON upload/preview, destination and install.
These routes and controls remain available; skins change presentation only.

## Design and verification criteria

Cards keep schedules and outputs ahead of decoration. Desktop cards use two
columns and stack on narrow screens. Status labels use text as well as color.
Controls retain labels, visible focus and original actions. Background refresh
and skin changes preserve unsaved edits. System fonts keep loading cheap.
Reduced motion disables transitions and hover transforms; no continuous motion.

Fixtures verify model discovery, persistence, background execution, output
containment and original API paths. HTTP tests cover tokens, origins and CSP.
Theme regressions cover descriptor validation, missing assets, retired
preferences, load failure/timeouts and competing stylesheet loads.
Browser verification covers all five appearances at desktop and narrow widths,
the shared management form, prior output folds and original navigation.
Fixtures are not live provider inference.