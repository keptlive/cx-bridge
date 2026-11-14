// Minimal DOM boundary: test controller decisions without a browser dependency.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[2], "utf8");
async function harness(saved, failure = false) {
  const listeners = {}, nodes = {}, links = [], timers = new Map();
  let sequence = 0;
  const element = () => ({
    dataset: {}, value: "", hidden: false, children: [], classList: { toggle() {}, remove() {} },
    replaceChildren(...items) { this.children = items; },
    append(...items) { this.children.push(...items); },
    removeAttribute(key) { delete this[key]; },
    addEventListener(name, fn) { this[name] = fn; },
    remove() { this.removed = true; }
  });
  for (const id of ["theme-select", "agents-title", "workspace-eyebrow", "theme-status", "theme-art"]) nodes[id] = element();
  const storage = { value: saved, getItem() { return this.value; }, setItem(k, v) { this.value = v; } };
  const doc = { documentElement: element(), head: { append(link) { links.push(link); } },
    getElementById: id => nodes[id], querySelector: () => null, querySelectorAll: () => [],
    createElement: element, createTextNode: text => ({ textContent: text }),
    addEventListener: (name, fn) => { listeners[name] = fn; } };
  const themes = ["expedition", "library"].map(id => ({ id, label: id, css: "/theme-" + id + ".css",
    title: id, emblems: [], layout: "balanced", artMotion: "none" }));
  const context = { document: doc, window: {}, localStorage: storage,
    Option: function(label, value) { this.label = label; this.value = value; },
    fetch: async () => { if (failure) throw Error("offline"); return { ok: true, json: async () => ({ themes }) }; },
    setTimeout: fn => { timers.set(++sequence, fn); return sequence; }, clearTimeout: id => timers.delete(id) };
  vm.runInNewContext(source, context);
  listeners.DOMContentLoaded();
  await new Promise(resolve => setImmediate(resolve));
  return { nodes, links, storage, doc, timers, context,
    choose(id) { nodes["theme-select"].change({ target: { value: id } }); } };
}
(async () => {
  for (const retired of ["celestial", "unknown"]) {
    const h = await harness(retired);
    assert.equal(h.doc.documentElement.dataset.theme, "professional");
    assert.equal(h.storage.value, "professional");
    assert.equal(h.links.length, 0);
  }
  const h = await harness("expedition");
  h.links[0].onload();
  assert.equal(h.doc.documentElement.dataset.theme, "expedition");
  h.choose("library");
  const late = h.links[1];
  h.choose("professional");
  late.onload();
  assert.equal(h.doc.documentElement.dataset.theme, "professional");
  assert(late.removed);
  h.choose("library");
  h.links[2].onerror();
  assert.equal(h.storage.value, "professional");
  assert.match(h.nodes["theme-status"].textContent, /unavailable/);
  h.choose("expedition");
  [...h.timers.values()][0]();
  assert.equal(h.doc.documentElement.dataset.theme, "professional");
  assert(h.links[3].removed);
  const offline = await harness("library", true);
  assert.equal(offline.doc.documentElement.dataset.theme, "professional");
  assert.match(offline.nodes["theme-status"].textContent, /unavailable/);
  console.log("theme controller retirement, failure, timeout and switch races passed");
})().catch(error => { console.error(error); process.exitCode = 1; });
