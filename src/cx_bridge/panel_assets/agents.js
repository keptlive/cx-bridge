"use strict";

// Separate from Activity and Connectors so their existing paths stay intact.
const libraryState = { data: { agents: [], runs: [] }, agent: null, task: null, models: [],
  dirty: false, busy: false, modelTicket: 0, run: null, listFingerprint: "", runFingerprint: "", detailFingerprint: "", overviewFingerprint: "", cardsFingerprint: "" };

function agentTab(name) {
  for (const button of document.querySelectorAll("[data-agent-tab]")) {
    const active = button.dataset.agentTab === name;
    button.setAttribute("aria-pressed", String(active));
    byId("agent-" + button.dataset.agentTab).hidden = !active;
  }
}

function portrait(agent) {
  const face = node("span", "", "agent-portrait");
  face.setAttribute("aria-hidden", "true");
  face.dataset.emblemSeed = String(parseInt(agent.id.slice(-8), 16));
  face.dataset.emblemVariant = String(Number(face.dataset.emblemSeed) % 4);
  face.append(node("span", (agent.name.match(/\p{L}/gu) || ["A"]).slice(0, 2).join("").toUpperCase(), "agent-monogram"));
  const emblem = node("img", "", "agent-emblem"); emblem.alt = ""; emblem.hidden = true;
  face.append(emblem);
  window.CXAppearance?.decoratePortrait(face);
  return face;
}

function canNavigate() {
  if (libraryState.busy) return false;
  if (!libraryState.dirty) return true;
  notice("library-notice", "You have unsaved edits. Save them, or use Reload to discard them before switching.", true);
  return false;
}

function showManagement() {
  byId("agent-management").hidden = false;
  byId("agent-cards").hidden = true;
}

function renderCards() {
  const data = libraryState.data;
  const fingerprint = JSON.stringify(data.agents.map((a) => [a, data.runs.filter((r) => r.agent_id === a.id), (data.triggers || []).filter((t) => t.agent_id === a.id)]));
  if (fingerprint === libraryState.cardsFingerprint) return;
  libraryState.cardsFingerprint = fingerprint;
  const expanded = new Set([...byId("agent-cards").querySelectorAll("details[open]")].map((d) => d.dataset.run));
  const cards = data.agents.map((agent) => {
    const card = node("article", "", "card team-card");
    card.classList.add("card-color-" + (parseInt(agent.id.slice(0, 2), 16) % 4));
    const runs = data.runs.filter((r) => r.agent_id === agent.id);
    const heading = node("div", "", "entry-head");
    const title = node("div"); title.append(node("h2", agent.name), node("p", agent.model + " · " + agent.target, "meta"));
    const identity = node("div", "", "agent-identity"); identity.append(portrait(agent), title);
    heading.append(identity, status(runs[0]?.state || "ready"));
    const schedule = node("div", "", "card-schedule");
    schedule.append(node("p", "TASKS & SCHEDULE", "eyebrow"));
    if (!agent.tasks.length) schedule.append(node("p", "No tasks yet. Ask Claude or Codex to define one.", "muted"));
    for (const task of agent.tasks) {
      const row = node("div", "", "card-task");
      const copy = node("div");
      copy.append(node("strong", task.name), node("p", task.enabled ? "Next: " + formatTime(task.next_run) + " · " + ({0:"Once",3600:"Hourly",86400:"Every 24h",604800:"Every 7d"}[task.interval]) : "On demand · schedule off", "meta"));
      for (const trigger of (data.triggers || []).filter((t) => t.task_id === task.id)) {
        const sourceLabel = trigger.kind === "folder" ? trigger.pattern + " in " + trigger.source.split(/[\\/]/).filter(Boolean).pop() : trigger.source;
        const sourceLine = node("p", (trigger.enabled ? "Watching · " : "Paused · ") + sourceLabel + " · every " + trigger.poll_seconds + "s", "meta");
        sourceLine.title = trigger.source; copy.append(sourceLine);
        copy.append(node("p", trigger.error || (trigger.last_poll ? "Last checked " + formatTime(trigger.last_poll) + (trigger.pending ? " · " + trigger.pending + " waiting" : "") : "Waiting for first check"), trigger.error ? "notice error" : "meta"));
      }
      if (task.file_error || task.schedule_error) copy.append(node("p", task.file_error || task.schedule_error, "notice error"));
      const run = node("button", "Run now", "button small"); run.type = "button";
      run.disabled = runs.some((r) => ["running", "queued"].includes(r.state));
      run.setAttribute("aria-label", "Run " + task.name + " now");
      run.addEventListener("click", () => libraryAction(run, async () => {
        await request("/api/library/run", { task_id: task.id }); await refreshLibrary();
        notice("library-notice", task.name + " queued in the background.");
      }));
      row.append(copy, run); schedule.append(row);
    }
    const history = node("div", "", "card-history"); history.append(node("p", "PREVIOUS RUNS & OUTPUTS", "eyebrow"));
    if (!runs.length) history.append(node("p", "Reports and files will appear here after the first run.", "muted"));
    for (const run of runs.slice(0, 8)) {
      const fold = node("details"); fold.dataset.run = run.id;
      const summary = node("summary", run.task_name + " · " + formatTime(run.created_at)); summary.append(status(run.state));
      const result = node("div", "", "card-run-result");
      let loaded = false;
      const populate = async () => {
        if (!fold.open || loaded) return;
        loaded = true;
        try {
          const detail = await request("/api/library/result?id=" + encodeURIComponent(run.id));
          result.replaceChildren(node("p", detail.report?.summary || detail.error || "Final response", "body"));
          if (detail.report?.links) for (const link of detail.report.links) {
            const a = node("a", link.label, "button small"); a.href = link.url; a.target = "_blank"; a.rel = "noopener noreferrer"; result.append(a);
          }
          result.append(node("pre", displayResponse(detail) || "Waiting for the agent…", "result-text"));
          if (detail.files.length) result.append(node("p", "Files: " + detail.files.map((f) => f.path).join(", "), "meta"));
          const inspect = node("button", "Open files & exact inputs", "button small"); inspect.type = "button";
          inspect.addEventListener("click", () => { if (canNavigate()) { openAgent(agent); showManagement(); agentTab("outputs"); openRun(run.id); } });
          result.append(inspect);
        } catch (error) { result.replaceChildren(node("p", error.message, "notice error")); loaded = false; }
      };
      fold.append(summary, result); fold.addEventListener("toggle", populate);
      if (expanded.has(run.id)) { fold.open = true; populate(); }
      history.append(fold);
    }
    const manage = node("button", "Manage agent →", "button"); manage.type = "button";
    manage.addEventListener("click", () => { if (canNavigate()) { openAgent(agent); showManagement(); } });
    card.append(heading, schedule, history, manage); return card;
  });
  if (!cards.length) {
    const empty = node("div", "", "card empty-team");
    empty.append(node("h2", "Start with a conversation"), node("p", "Ask Claude or Codex to create a Terra agent, define its task, and schedule it. Its card will appear here automatically.", "muted"),
      node("blockquote", "Create a Terra agent called Release reviewer. Have it review this project every 24 hours and report any issues here.", "chat-example"));
    cards.push(empty);
  }
  byId("agent-cards").replaceChildren(...cards);
}

function displayResponse(run) {
  return run.report ? run.result.replace(/^```cx-report\s*\n[\s\S]*?\n```\s*$/gm, "").trim() : run.result;
}

function setDirty() {
  libraryState.dirty = true;
  byId("run-task").disabled = true;
}

async function libraryAction(button, work) {
  if (libraryState.busy) return;
  libraryState.busy = true;
  button.disabled = true;
  // Keep the saved revision and visible inputs stable while the request is pending.
  const controls = [...document.querySelectorAll("#agent-form input, #agent-form select, #agent-form textarea, #task-form input, #task-form select, #task-form textarea")];
  const disabled = controls.map((control) => control.disabled);
  controls.forEach((control) => { control.disabled = true; });
  notice("library-notice", "Working…");
  try { await work(); }
  catch (error) { notice("library-notice", error.message, true); }
  finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    button.disabled = false;
    libraryState.busy = false;
  }
}

function renderAgentList() {
  const data = libraryState.data;
  byId("team-count").textContent = data.agents.length;
  byId("scheduled-count").textContent = data.agents.flatMap((a) => a.tasks).filter((t) => t.enabled).length;
  byId("active-run-count").textContent = data.runs.filter((r) => ["running", "queued"].includes(r.state)).length;
  const fingerprint = JSON.stringify([data.agents.map((a) => [a.id, a.name, a.model, a.tasks.map((t) => [t.enabled, t.next_run])]), data.runs.map((r) => [r.id, r.state]), libraryState.agent?.id]);
  if (fingerprint === libraryState.listFingerprint) return;
  libraryState.listFingerprint = fingerprint;
  byId("agent-count").textContent = data.agents.length;
  items(byId("agent-list"), data.agents, (agent) => {
    const button = node("button", "", "agent-choice");
    button.type = "button";
    button.setAttribute("aria-pressed", String(agent.id === libraryState.agent?.id));
    const scheduled = agent.tasks.filter((task) => task.enabled).length;
    const identity = node("span", "", "agent-choice-identity"); identity.append(portrait(agent), node("strong", agent.name));
    button.append(identity, node("span", agent.model, "meta"),
      node("span", scheduled ? scheduled + " scheduled" : agent.tasks.length + " tasks", "meta"));
    const latest = data.runs.find((r) => r.agent_id === agent.id);
    if (latest) button.append(status(latest.state));
    button.addEventListener("click", () => { if (canNavigate()) openAgent(agent); });
    return button;
  }, "Your first agent starts here. Give it a name and a purpose.");
}

function renderOverview() {
  const agent = libraryState.data.agents.find((a) => a.id === libraryState.agent?.id);
  const runs = libraryState.data.runs.filter((r) => r.agent_id === agent?.id);
  const fingerprint = JSON.stringify([agent, runs]);
  if (fingerprint === libraryState.overviewFingerprint) return;
  libraryState.overviewFingerprint = fingerprint;
  const container = byId("agent-observatory");
  if (!agent) {
    container.replaceChildren(node("h2", "Start with a conversation"), node("p", "Ask Claude or Codex:", "muted"),
      node("blockquote", "Create a Terra agent called Release reviewer. Give it instructions to review this project, and schedule a release-readiness report every weekday I specify.", "chat-example"),
      node("p", "Your agent, its Markdown files, schedule, and results will appear here. Use Create manually or Edit agent if you want to define it yourself.", "muted"));
    return;
  }
  byId("agent-heading").textContent = agent.name;
  byId("agent-model-badge").textContent = agent.model;
  const head = node("div", "", "overview-summary");
  const active = runs.find((r) => ["running", "queued"].includes(r.state));
  head.append(node("p", active ? "WORK IN PROGRESS" : "LATEST ACTIVITY", "eyebrow"),
    node("h2", active ? active.task_name : runs[0] ? runs[0].task_name : "Ready for its first task"));
  if (runs.length) {
    const run = active || runs[0];
    const line = node("p", "", "meta"); line.append(status(run.state), node("span", formatTime(run.started_at || run.created_at)));
    head.append(line);
    if (run.error) head.append(node("p", run.error, "notice error"));
    if (run.report?.summary) head.append(node("p", run.report.summary, "body"));
    if (run.report?.links?.length) {
      const links = node("div", "", "result-links");
      for (const link of run.report.links) {
        const a = node("a", link.label, "button small"); a.href = link.url; a.target = "_blank"; a.rel = "noopener noreferrer"; links.append(a);
      }
      head.append(links);
    }
    const view = node("button", "Inspect run & outputs →", "button"); view.type = "button";
    view.addEventListener("click", () => { agentTab("outputs"); openRun(run.id); }); head.append(view);
  } else head.append(node("p", "Ask Claude or Codex to define and run a task for this agent.", "muted"));
  const tasks = node("div");
  tasks.append(node("h3", "Tasks & next runs"));
  if (!agent.tasks.length) tasks.append(node("p", "No tasks defined yet.", "empty muted"));
  for (const task of agent.tasks) {
    const row = node("article", "", "overview-task");
    const heading = node("div", "", "entry-head");
    heading.append(node("h3", task.name), status(task.enabled ? "scheduled" : "disabled"));
    const last = runs.find((r) => r.task_id === task.id);
    const repeat = { 0: "Once", 3600: "Every hour", 86400: "Every 24 hours", 604800: "Every 7 days" }[task.interval];
    row.append(heading, node("p", task.enabled ? repeat + " · Next " + formatTime(task.next_run) : "Manual runs · schedule off", "meta"));
    if (last) row.append(node("p", "Last run: " + (labels[last.state] || last.state) + " · " + formatTime(last.created_at), "meta"));
    if (task.file_error || task.schedule_error) row.append(node("p", task.file_error || task.schedule_error, "notice error"));
    const md = node("details"); md.append(node("summary", "Task instructions · .md"), node("p", task.file, "path muted"), node("pre", task.markdown, "result-text"));
    row.append(md); tasks.append(row);
  }
  const definition = node("details");
  definition.append(node("summary", "Agent instructions · AGENT.md"), node("p", agent.file, "path muted"), node("pre", agent.markdown, "result-text"));
  if (agent.file_error) definition.append(node("p", agent.file_error, "notice error"));
  const context = node("div", "", "overview-context");
  context.append(node("p", "Workspace", "eyebrow"), node("p", agent.cwd, "path muted"),
    node("p", agent.target + " · " + (agent.effort || "Default effort") + " · " + (agent.write ? "Workspace edits allowed" : "Read-only agent"), "meta"));
  container.replaceChildren(head, tasks, definition, context);
}

function renderTriggers() {
  byId("attach-trigger").disabled = !libraryState.task || libraryState.dirty;
  items(byId("trigger-list"), (libraryState.data.triggers || []).filter((t) => t.task_id === libraryState.task?.id), (trigger) => {
    const row = node("article", "", "overview-task");
    row.append(node("strong", (trigger.kind === "folder" ? "Folder · " : "MCP · ") + trigger.source),
      node("p", (trigger.enabled ? "Enabled" : "Paused") + " · every " + trigger.poll_seconds + " seconds · " + (trigger.last_poll ? "Last checked " + formatTime(trigger.last_poll) : "First check pending"), "meta"));
    if (trigger.error) row.append(node("p", trigger.error, "notice error"));
    const toggle = node("button", trigger.enabled ? "Pause trigger" : "Enable trigger", "button small"); toggle.type = "button";
    toggle.addEventListener("click", () => libraryAction(toggle, async () => {
      await request("/api/library/trigger", {id: trigger.id, revision: trigger.revision, task_id: trigger.task_id,
        kind: trigger.kind, source: trigger.source, pattern: trigger.pattern, poll_seconds: trigger.poll_seconds, enabled: !trigger.enabled});
      await refreshLibrary(); notice("library-notice", "Trigger updated.");
    }));
    row.append(toggle); return row;
  }, "No event triggers attached. Save a task before adding one.");
}

function renderRuns() {
  const runs = libraryState.data.runs.filter((run) => run.agent_id === libraryState.agent?.id);
  const fingerprint = JSON.stringify([runs, libraryState.run]);
  if (fingerprint === libraryState.runFingerprint) return;
  libraryState.runFingerprint = fingerprint;
  items(byId("run-list"), runs, (run) => {
    const row = node("article", "", "run-row");
    const copy = node("div");
    copy.append(node("h3", run.task_name), node("p", formatTime(run.created_at) + " · " + run.model + " · " + run.trigger, "meta"));
    if (run.report?.summary) copy.append(node("p", run.report.summary, "body"));
    const button = node("button", "View outputs", "button small");
    button.type = "button";
    button.addEventListener("click", () => openRun(run.id));
    row.append(copy, status(run.state), button);
    return row;
  }, "No runs yet. Save a task, then run it now or enable its schedule.");
}

async function refreshLibrary() {
  libraryState.data = await request("/api/library");
  const worker = libraryState.data.worker;
  byId("runner-status").textContent = worker.running ? (worker.stopping ? "Runner stopping after current task" : "● Background runner active") : "○ Background runner stopped";
  byId("runner-toggle").textContent = worker.running ? "Stop after current task" : "Start runner";
  byId("runner-toggle").disabled = worker.stopping && worker.running;
  renderAgentList();
  renderRuns();
  renderOverview();
  renderCards();
  renderTriggers();
  if (libraryState.run && !byId("agent-outputs").hidden) await openRun(libraryState.run, false);
}

function fillEfforts(chosen = "") {
  const model = libraryState.models.find((row) => row.id === byId("worker-model").value);
  byId("worker-effort").replaceChildren(new Option("Client default", ""));
  for (const effort of model?.efforts || []) byId("worker-effort").add(new Option(effort, effort));
  byId("worker-effort").value = chosen;
}

async function loadModels(chosen = byId("worker-model").value, effort = byId("worker-effort").value) {
  const ticket = ++libraryState.modelTicket;
  const target = byId("worker-target").value;
  const cwd = byId("worker-cwd").value;
  byId("refresh-models").disabled = true;
  notice("model-notice", "Reading the client’s model catalog…");
  try {
    const result = await request("/api/models", { target, cwd });
    if (ticket !== libraryState.modelTicket) return;
    libraryState.models = result.models;
    byId("worker-model").replaceChildren(new Option("Choose a model", ""));
    for (const model of result.models) byId("worker-model").add(new Option(model.name, model.id));
    const available = result.models.some((model) => model.id === chosen);
    byId("worker-model").value = available ? chosen : "";
    fillEfforts(available ? effort : "");
    notice("model-notice", chosen && !available ? "The saved model is no longer reported by this client. Choose an available model." : result.models.length + " models available. Model access is checked again when saving.");
  } catch (error) {
    if (ticket !== libraryState.modelTicket) return;
    libraryState.models = [];
    byId("worker-model").replaceChildren(new Option("Model discovery unavailable", ""));
    fillEfforts();
    notice("model-notice", error.message, true);
  } finally { if (ticket === libraryState.modelTicket) byId("refresh-models").disabled = false; }
}

function openAgent(agent = null) {
  libraryState.agent = agent;
  libraryState.dirty = false;
  libraryState.run = null;
  byId("run-detail").hidden = true;
  byId("agent-heading").textContent = agent?.name || "Create an agent";
  byId("agent-subtitle").textContent = agent ? "YOUR AGENT" : "A NEW TEAM MEMBER";
  byId("agent-model-badge").textContent = agent?.model || "Choose a model";
  byId("worker-name").value = agent?.name || "";
  if (agent) { byId("worker-target").value = agent.target; byId("worker-cwd").value = agent.cwd; }
  byId("worker-write").checked = agent?.write || false;
  byId("worker-markdown").value = agent?.markdown || "";
  byId("worker-file").textContent = agent?.file || "A private AGENT.md is created when you save.";
  byId("task-gate").hidden = Boolean(agent);
  byId("task-content").hidden = !agent;
  byId("task-picker").replaceChildren(new Option("New task", ""));
  for (const task of agent?.tasks || []) byId("task-picker").add(new Option(task.name + (task.enabled ? " · Scheduled" : ""), task.id));
  openTask(null);
  notice("library-notice", agent?.file_error || "", Boolean(agent?.file_error));
  renderAgentList();
  renderRuns();
  renderOverview();
  agentTab(agent ? "overview" : "definition");
  loadModels(agent?.model || "", agent?.effort || "");
}

function openTask(task) {
  libraryState.task = task;
  byId("task-picker").value = task?.id || "";
  byId("task-name").value = task?.name || "";
  byId("task-markdown").value = task?.markdown || "";
  byId("task-file").textContent = task?.file || "A private task .md file is created when you save.";
  byId("task-enabled").checked = task?.enabled || false;
  byId("task-interval").value = String(task?.interval || 0);
  const date = new Date(task?.next_run || Date.now() + 3600000);
  byId("task-next").value = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  byId("task-next").required = Boolean(task?.enabled);
  byId("run-task").disabled = !task;
  byId("save-task").textContent = task?.enabled ? "Save & enable schedule" : "Save task";
  renderTriggers();
  notice("library-notice", task?.file_error || task?.schedule_error || "", Boolean(task?.file_error || task?.schedule_error));
}

async function openRun(id, explicit = true) {
  libraryState.run = id;
  try {
    const run = await request("/api/library/result?id=" + encodeURIComponent(id));
    if (libraryState.run !== id) return;
    const fingerprint = JSON.stringify(run);
    const container = byId("run-detail");
    container.hidden = false;
    if (fingerprint === libraryState.detailFingerprint) return;
    libraryState.detailFingerprint = fingerprint;
    const heading = node("div", "", "entry-head");
    heading.append(node("h2", run.task_name), status(run.state));
    const children = [heading, node("p", "Run " + run.id, "path muted")];
    if (run.error) children.push(node("p", run.error, "notice error"));
    if (run.report) {
      children.push(node("h3", "Reported outcome"), node("p", run.report.summary, "body"));
      const links = node("div", "", "result-links");
      for (const link of run.report.links) {
        const anchor = node("a", link.label, "button");
        anchor.href = link.url; anchor.target = "_blank"; anchor.rel = "noopener noreferrer";
        links.append(anchor);
      }
      children.push(links);
    }
    const response = node("details");
    response.open = !run.report;
    response.append(node("summary", "Final response · RESULT.md"), node("pre", displayResponse(run) || "Waiting for a response…", "result-text"));
    if (run.result_truncated) response.append(node("p", "Preview truncated. Download RESULT.md for the complete response.", "muted"));
    children.push(response, node("h3", "Output files"));
    const files = node("div", "", "output-files");
    for (const file of run.files) {
      const button = node("button", file.path + " · " + file.size.toLocaleString() + " bytes ↓", "button small");
      button.type = "button";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const result = await request("/api/library/output?" + new URLSearchParams({ id, path: file.path }));
          const blob = new Blob([Uint8Array.from(atob(result.data), (c) => c.charCodeAt(0))]);
          const url = URL.createObjectURL(blob);
          const anchor = node("a"); anchor.href = url; anchor.download = result.name;
          document.body.append(anchor); anchor.click(); anchor.remove();
          setTimeout(() => URL.revokeObjectURL(url), 10000);
        } catch (error) { notice("library-notice", error.message, true); }
        finally { button.disabled = false; }
      });
      files.append(button);
    }
    if (!run.files.length) files.append(node("p", "No output files recorded yet.", "muted"));
    children.push(files);
    if (run.files_truncated) children.push(node("p", "Showing the first 200 files. Open the output folder for the rest.", "muted"));
    if (run.output_dir) children.push(node("p", run.output_dir, "path muted"));
    const inputs = node("details"); inputs.append(node("summary", "Exact Markdown used for this run"));
    for (const file of run.inputs) inputs.append(node("h3", file.name), node("pre", file.text, "result-text"));
    children.push(inputs);
    container.replaceChildren(...children);
    if (explicit) container.scrollIntoView({ block: "nearest", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  } catch (error) { notice("library-notice", error.message, true); }
}

async function startAgents() {
  for (const button of document.querySelectorAll("[data-agent-tab]")) button.addEventListener("click", () => { if (canNavigate()) agentTab(button.dataset.agentTab); });
  for (const form of ["agent-form", "task-form"]) byId(form).addEventListener("input", setDirty);
  byId("new-agent").addEventListener("click", () => { if (canNavigate()) { openAgent(); showManagement(); byId("worker-name").focus(); } });
  byId("close-management").addEventListener("click", () => { if (canNavigate()) { byId("agent-management").hidden = true; byId("agent-cards").hidden = false; } });
  byId("refresh-models").addEventListener("click", () => loadModels());
  for (const id of ["worker-target", "worker-cwd"]) byId(id).addEventListener("change", () => loadModels());
  byId("worker-model").addEventListener("change", () => fillEfforts());
  byId("task-enabled").addEventListener("change", () => {
    byId("task-next").required = byId("task-enabled").checked;
    byId("save-task").textContent = byId("task-enabled").checked ? "Save & enable schedule" : "Save task";
  });
  byId("task-picker").addEventListener("change", () => {
    if (canNavigate()) openTask(libraryState.agent.tasks.find((task) => task.id === byId("task-picker").value) || null);
    else byId("task-picker").value = libraryState.task?.id || "";
  });
  byId("new-task").addEventListener("click", () => { if (canNavigate()) { openTask(null); byId("task-name").focus(); } });
  byId("reload-library").addEventListener("click", (event) => libraryAction(event.currentTarget, async () => {
    await refreshLibrary();
    openAgent(libraryState.data.agents.find((agent) => agent.id === libraryState.agent?.id) || null);
    notice("library-notice", "Reloaded saved files. Unsaved edits were discarded.");
  }));
  byId("runner-toggle").addEventListener("click", (event) => libraryAction(event.currentTarget, async () => {
    await request("/api/scheduler", { action: libraryState.data.worker.running ? "stop" : "start" });
    await refreshLibrary(); notice("library-notice", "Runner updated.");
  }));
  byId("agent-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const data = { id: libraryState.agent?.id, revision: libraryState.agent?.revision, name: byId("worker-name").value,
      target: byId("worker-target").value, cwd: byId("worker-cwd").value, model: byId("worker-model").value,
      effort: byId("worker-effort").value, write: byId("worker-write").checked, markdown: byId("worker-markdown").value };
    libraryAction(event.submitter, async () => {
      const saved = await request("/api/library/agent", data);
      await refreshLibrary();
      openAgent(libraryState.data.agents.find((agent) => agent.id === saved.id));
      notice("library-notice", "Agent saved. Add a task in Tasks & schedule.");
    });
  });
  byId("task-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const next = byId("task-next").value;
    const data = { id: libraryState.task?.id, revision: libraryState.task?.revision, agent_id: libraryState.agent.id,
      name: byId("task-name").value, markdown: byId("task-markdown").value, enabled: byId("task-enabled").checked,
      interval: Number(byId("task-interval").value), next_run: next ? new Date(next).toISOString() : null };
    libraryAction(event.submitter, async () => {
      const saved = await request("/api/library/task", data);
      await refreshLibrary();
      openAgent(libraryState.data.agents.find((agent) => agent.id === saved.agent_id));
      openTask(libraryState.agent.tasks.find((task) => task.id === saved.id));
      agentTab("tasks");
      notice("library-notice", saved.enabled ? "Task saved. Its schedule will run automatically in the background." : "Task saved. Run it whenever you’re ready.");
    });
  });
  byId("run-task").addEventListener("click", (event) => libraryAction(event.currentTarget, async () => {
    const run = await request("/api/library/run", { task_id: libraryState.task.id });
    await refreshLibrary(); agentTab("outputs"); await openRun(run.id);
    notice("library-notice", "Task queued. You can close this panel while the runner works.");
  }));
  byId("trigger-kind").addEventListener("change", () => {
    const mcp = byId("trigger-kind").value === "mcp";
    byId("trigger-folder-label").hidden = mcp;
    byId("trigger-pattern-label").hidden = mcp;
    byId("trigger-mcp-label").hidden = !mcp;
    byId("trigger-help").textContent = mcp ? "Ask Claude or Codex to configure a read-only MCP poll source with the desired Jira project or Slack channel filter. Existing items are baselined; new IDs trigger the task." : "The first check records existing files. New or changed files trigger after they settle.";
  });
  byId("trigger-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!libraryState.task || libraryState.dirty) return;
    const data = { task_id: libraryState.task.id, kind: byId("trigger-kind").value,
      source: byId("trigger-kind").value === "folder" ? byId("trigger-folder").value : byId("trigger-source").value,
      pattern: byId("trigger-pattern").value, poll_seconds: Number(byId("trigger-seconds").value), enabled: true };
    libraryAction(event.submitter, async () => {
      await request("/api/library/trigger", data); await refreshLibrary();
      notice("library-notice", "Trigger attached. The first poll records a baseline; new items will wake this task.");
    });
  });
  try {
    const settings = await request("/api/settings");
    byId("worker-cwd").value = settings.cwd;
    for (const target of settings.targets.filter((target) => target.kind === "codex")) byId("worker-target").add(new Option(target.name, target.name));
    await refreshLibrary();
    const sources = await request("/api/library/sources");
    for (const source of sources.sources) byId("trigger-source").add(new Option(source.label, source.id));
    openAgent(libraryState.data.agents[0] || null);
    agentTab("overview");
  } catch (error) { notice("library-notice", error.message, true); }
  setInterval(() => {
    if (state.view === "agents" && !document.hidden && !libraryState.busy) refreshLibrary().catch((error) => notice("library-notice", error.message, true));
  }, 4000);
}
startAgents();
