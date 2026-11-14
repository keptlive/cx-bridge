# Local panel skins

**Professional is the default.** The Appearance control switches to Celestial,
the optional astrological skin. Selection is stored locally for the panel's
origin, not in agent definitions or server configuration. Switching changes
presentation only: it does not reload tasks, reset unsaved forms, launch a
worker or call a model. If browser storage is unavailable, selection still
works for the current page. If a skin cannot load, Professional remains usable.

## Add a skin

1. Create `src/cx_bridge/panel_assets/theme-NAME.css`, with a lowercase name made
   of letters, digits and hyphens. Start with CSS custom properties; override
   component selectors only when necessary.
2. Add an entry to the small `themes` array in `panel_assets/themes.js`, copying
   the Professional or Celestial entry. Point `css` at `/theme-NAME.css`.
3. Reload the panel. The selector automatically includes the new entry.

No backend route registration, new dependency, font download, bundle step or
model instruction is needed. The package already includes these local assets.
Only the selected optional stylesheet is requested. Existing skins do not
duplicate the UI or its behavior. The server serves only `theme-*.css` files
from its packaged asset directory; paths and symlinks cannot escape it.

The shared `panel.css` owns layout, controls, responsive behavior, and the
Professional defaults. Useful semantic properties:

| Token | Role |
| --- | --- |
| `--bg` | Page background |
| `--paper` | Cards and reading surfaces |
| `--ink` | Primary text |
| `--muted` | Secondary text |
| `--border` | Separators |
| `--accent` | Actions, focus and selection |
| `--accent-bg` | Soft selected-state background |
| `--font`, `--mono` | Interface and literal-source type |

For example, a minimal skin can contain only:

```css
:root {
  --bg: #f7f5f0;
  --paper: #fffdf8;
  --ink: #343128;
  --accent: #586745;
  --accent-bg: #edf0e6;
}
```

Optional registry copy (`eyebrow`, `title`, `accent`, `mark`) is plain text.
Leave the Professional values for a neutral skin. Celestial adds decorative
SVG zodiac linework and planetary glyphs; these never claim actual astrological
data. Shared user content, Markdown, schedules, statuses and controls remain
unchanged. Preserve text status labels, keyboard focus, narrow layouts and
`prefers-reduced-motion` behavior when authoring a new skin.
