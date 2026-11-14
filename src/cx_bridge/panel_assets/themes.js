"use strict";

// Data-only local manifests supply skins. Appearance never calls a model.
(() => {
  const professional = { id: "professional", label: "Professional", css: null,
    eyebrow: "WORKSPACE", title: "Agents", accent: "", mark: "CX", emblems: [],
    layout: "balanced", emblemTreatment: "tile", cardEdge: "none", artMotion: "none" };
  const key = "cx-bridge.theme";
  let themes = [professional], active = professional, stylesheet = null, ticket = 0, message = "";
  let preferred = "professional";
  try { preferred = localStorage.getItem(key) || preferred; } catch { /* Use the default. */ }

  function decoratePortrait(face) {
    const img = face.querySelector(".agent-emblem");
    const emblems = active.emblems || [];
    const seed = Number(face.dataset.emblemSeed) || 0;
    const emblem = emblems[seed % emblems.length];
    face.dataset.emblemVariant = String(emblem ? seed % emblems.length : seed % 4);
    face.classList.toggle("has-emblem", Boolean(emblem));
    img.hidden = !emblem;
    img.onerror = () => { img.hidden = true; face.classList.remove("has-emblem"); };
    if (emblem) { img.src = emblem.src; img.title = emblem.label; }
    else { img.removeAttribute("src"); img.removeAttribute("title"); }
  }
  window.CXAppearance = { decoratePortrait };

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
    const root = document.documentElement.dataset;
    root.theme = active.id;
    root.skinLayout = active.layout;
    root.emblemTreatment = active.emblemTreatment;
    root.cardEdge = active.cardEdge;
    root.artMotion = active.artMotion;
    const art = document.getElementById("theme-art");
    if (art) {
      art.hidden = !active.illustration;
      art.onerror = () => { art.hidden = true; };
      if (active.illustration) art.src = active.illustration;
      else art.removeAttribute("src");
    }
    document.querySelectorAll("[data-emblem-seed]").forEach(decoratePortrait);
  }
  function remember(id) {
    try { localStorage.setItem(key, id); } catch { /* Selection still works for this page. */ }
  }
  function choose(id, persist = true) {
    const theme = themes.find((entry) => entry.id === id) || professional;
    const current = ++ticket;
    const finish = (link, error = false) => {
      if (current !== ticket) { link?.remove(); return; }
      stylesheet?.remove();
      stylesheet = error ? null : link;
      if (error) link?.remove();
      active = error ? professional : theme;
      message = error ? "Theme unavailable. Using Professional." : "";
      if (persist || error || theme.id !== id) remember(active.id);
      paintChrome();
    };
    if (!theme.css) { finish(null); return; }
    message = "Loading appearance…";
    paintChrome();
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = theme.css;
    let settled = false;
    const settle = (error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timeout);
      link.onload = link.onerror = null;
      finish(link, error);
    };
    const timeout = setTimeout(() => settle(true), 8000);
    link.onload = () => settle(false);
    link.onerror = () => settle(true);
    document.head.append(link);
  }
  function populate() {
    const select = document.getElementById("theme-select");
    if (select) select.replaceChildren(...themes.map((theme) => new Option(theme.label, theme.id)));
    paintChrome();
  }
  document.addEventListener("DOMContentLoaded", () => {
    populate();
    document.getElementById("theme-select")?.addEventListener("change", (event) => choose(event.target.value));
  });
  fetch("/themes.json").then((response) => {
    if (!response.ok) throw new Error("Catalog unavailable");
    return response.json();
  }).then((catalog) => {
    themes = [professional, ...catalog.themes];
    populate();
    choose(preferred, false);
  }).catch(() => {
    choose("professional", false);
    message = "Additional appearances unavailable. Using Professional.";
    paintChrome();
  });
})();