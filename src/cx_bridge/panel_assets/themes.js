"use strict";

// Add a local CSS file and one entry here to introduce a skin. No API/model calls.
(() => {
  const themes = [
    { id: "professional", label: "Professional", css: null, eyebrow: "WORKSPACE", title: "Agents", accent: "", mark: "CX" },
    { id: "celestial", label: "Celestial", css: "/theme-celestial.css", eyebrow: "THE AGENT OBSERVATORY", title: "Your constellation,", accent: "at work.", mark: "✧" },
  ];
  const key = "cx-bridge.theme";
  let active = themes[0], stylesheet = null, ticket = 0, message = "";

  function paintChrome() {
    const select = document.getElementById("theme-select");
    if (select) select.value = active.id;
    const heading = document.getElementById("agents-title");
    if (heading) {
      heading.replaceChildren(document.createTextNode(active.title));
      if (active.accent) {
        const emphasis = document.createElement("em");
        emphasis.textContent = active.accent;
        heading.append(document.createElement("br"), emphasis);
      }
    }
    const eyebrow = document.getElementById("workspace-eyebrow");
    if (eyebrow) eyebrow.textContent = active.eyebrow;
    const mark = document.querySelector(".mark");
    if (mark) mark.textContent = active.mark;
    const status = document.getElementById("theme-status");
    if (status) status.textContent = message;
  }

  function remember(id) {
    try { localStorage.setItem(key, id); } catch { /* Restricted storage: selection still works for this page. */ }
  }

  function choose(id, persist = true) {
    const theme = themes.find((entry) => entry.id === id) || themes[0];
    const current = ++ticket;
    const finish = (link, error = false) => {
      if (current !== ticket) { link?.remove(); return; }
      stylesheet?.remove();
      stylesheet = error ? null : link;
      if (error) link?.remove();
      active = error ? themes[0] : theme;
      document.documentElement.dataset.theme = active.id;
      message = error ? "Theme unavailable. Using Professional." : "";
      if (persist || error) remember(active.id);
      paintChrome();
    };
    if (!theme.css) { finish(null); return; }
    message = "Loading appearance…";
    paintChrome();
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = theme.css;
    link.onload = () => finish(link);
    link.onerror = () => finish(link, true);
    document.head.append(link);
  }

  let preferred = "professional";
  try { preferred = localStorage.getItem(key) || preferred; } catch { /* Use the default. */ }
  choose(preferred, false);
  document.addEventListener("DOMContentLoaded", () => {
    const select = document.getElementById("theme-select");
    select.replaceChildren(...themes.map((theme) => new Option(theme.label, theme.id)));
    select.addEventListener("change", () => choose(select.value));
    paintChrome();
  });
})();
