# Local panel skins

Professional is the neutral default. Appearance offers Expedition, Enchanted
Library, Botanical Garden and Maritime. Celestial is retired: saved Celestial
or unknown selections migrate to Professional. Appearance is local to the
browser origin; no server settings, agent instructions or model tokens change.

## Add a skin

Create `theme-NAME.json` and `theme-NAME.css` in
`src/cx_bridge/panel_assets/`. No JavaScript registry or backend route edits are
needed. The server discovers and validates manifests at `/themes.json`.
Names use lowercase letters, digits and hyphens. Invalid manifests are omitted
from the catalog and listed by filename under `unavailable`.

Example descriptor (all fields except id are optional):

```json
{
  "template_version": 1,
  "id": "example",
  "label": "Example",
  "order": 50,
  "eyebrow": "WORKSPACE",
  "title": "Good work,",
  "accent": "clearly seen.",
  "mark": "CX",
  "description": "A quiet working surface.",
  "layout": "balanced",
  "emblemTreatment": "tile",
  "cardEdge": "none",
  "artMotion": "none"
}
```

Optional `illustration` names a local `theme-NAME-scene.svg`. Optional
`emblems` contains up to eight `{"src":"theme-NAME-book.svg","label":"Book"}`
entries. Files must exist inside the assets directory, with the same skin
prefix. Use inert, self-contained SVG; no scripts, external resources or fonts.
Artwork is rendered as an image, not injected HTML. Only the selected skin's
CSS/art is fetched. Each included skin is roughly 10 KB before compression.

## Shared presentation contract

| Slot | Choices or tokens |
| --- | --- |
| Composition | layout: balanced, compact, editorial |
| Portrait frame | emblemTreatment: tile, stamp, medallion |
| Card edge | cardEdge: none, rule, spine |
| Motion | artMotion: none, hover; no continuous animation |
| Main palette | --bg, --paper, --ink, --muted, --border, --accent, --accent-bg |
| Surfaces | --surface-inset, --surface-toolbar, --surface-band, --surface-selected, --surface-code |
| Controls | --input-border, --action-hover, --focus-ring, --border-strong |
| Typography | --font, --mono, --heading-font |
| Geometry | --card-radius, --card-shadow, --hero-art-size, --emblem-size |
| Decoration | --ornament-accent (separate from status colors) |

Scope custom rules to `:root[data-theme="NAME"]`. The shared markup exposes
`.workspace-head`, `.workspace-intro`, `.theme-art`, `.team-card`,
`.agent-portrait` and `.agent-emblem`. Each portrait has a deterministic
`data-emblem-variant` based on agent ID, reused on its card and management
sidebar. It stays stable across rerenders; changing the emblem list/order can
change the assigned artwork. If images fail, readable monograms return.

Header typography, inset/selected/code surfaces, bands, card edges, portrait
frames and motion have shared implementations; override tokens first.
Additional CSS can provide restrained local textures and illustrated framing.
Do not hide or rename functional controls, replace status meanings, or modify
application behavior. Keep text status labels and keyboard focus visible.

## Resilience and cost

Switching only updates the stylesheet and decorative nodes, preserving forms
and current view. Saved choices survive reloads. Missing CSS or an eight-second
load timeout falls back to Professional. Stale loads cannot replace a newer
selection. Restricted browser storage does not prevent selection. A failed
catalog leaves Professional usable with a visible message. Reduced-motion
preferences disable entrance/hover transitions and transforms.

There are no dependencies, model calls, per-agent prompts or runtime template
compilation. A manifest is bounded to 16 KB; text fields are bounded and
rendered as text, with same-origin, contained CSS/SVG paths.

## Designer feedback incorporated

Each skin was built by a separate subagent, with two requested recommendations.

| Designer | Recommendation 1 | Recommendation 2 |
| --- | --- | --- |
| Expedition | Reusable inset, toolbar, selected and code surface tokens | Declarative composition, illustration placement and card edges |
| Enchanted Library | Shared header/inset/history surface grammar | Stable, named authored emblems on cards and in the sidebar |
| Botanical Garden | Surface, focus, input and hover tokens that preserve status semantics | Stable emblem variants and decorative card/illustration slots |
| Maritime | Shared information-band treatment for metrics and runner state | Separate ornament color and explicit none/hover motion policy |

All eight shaped the shared contract above. Similar suggestions intentionally
share one implementation rather than adding per-skin code. Emblem artwork
carries its own palette, while frame/surface tokens support light or dark
surroundings without a second asset download.

## Verification checklist

Check desktop and narrow widths, keyboard focus, reduced motion, status labels,
open run reports, management forms and Activity/Connectors navigation. Switch
with unsaved text, reload a saved selection, and test missing stylesheets.
Run the Windows/WSL regression suites, including catalog validation and the Node
controller harness. Package smoke tests discover all four skins from the
installed wheel, preventing source-only assets from passing release checks.