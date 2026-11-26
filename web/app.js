import { icon } from "/icons.js";

const app = document.querySelector("#app");
const dialog = document.querySelector("#dialog");
const notice = document.querySelector("#notice");
const state = {
  projects: [], project: null, records: [], registry: { roles: {}, models: {}, routes: {} },
  page: "overview", lane: null, status: "", filter: "", query: "", verification: "",
  menu: false, busy: false, worker: false
};
const nav = [
  ["overview", "Overview", "grid"], ["lanes", "Research lanes", "lanes"], ["timeline", "Round timeline", "clock"],
  ["knowledge", "Knowledge base", "book"], ["decisions", "Decisions", "decision"], ["activity", "Agent activity", "activity"],
  ["settings", "Model settings", "settings"]
];
const labels = {
  under_review: "Under review", requires_human_review: "Needs review", awaiting_approval: "Awaiting approval",
  stopped: "Paused", resources: "Allocate resources", split: "Create a sub-lane", literature: "Request literature review",
  experiment: "Request experiment", terminate: "Terminate lane", continue: "Continue lane", complete: "Complete lane",
  escalate: "Escalate lane", merge: "Merge lanes", revise: "Revise lane objective"
};
const laneIcons = [["bars", ""], ["math", "blue"], ["search", "amber"], ["book", "green"], ["activity", ""], ["flask", "blue"]];
const inactiveLanes = new Set(["merged", "terminated", "completed"]);
const encoder = new Intl.NumberFormat();
const fmt = (number) => encoder.format(number);
const safe = (value) => String(value ?? "").replace(/[&<>"']/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
})[character]);
const word = (value) => labels[value] || String(value || "").replace(/_/g, " ").replace(/^./, (match) => match.toUpperCase());
const time = (value) => value ? new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }).format(new Date(value)) : "";
const pending = () => state.project?.decisions.filter((item) => item.state === "pending") || [];
const running = () => state.project?.rounds.some((item) => item.state === "running");
const projectPath = (suffix = "") => "/api/projects/" + state.project.id + suffix;
const roleName = (role) => state.registry.roles[role] || word(role);
const laneById = (id) => state.project?.lanes.find((lane) => lane.id === id);
const chip = (name, text = word(name)) => `<span class="chip ${safe(name)}"><b></b>${safe(text)}</span>`;
const btn = (name, title, glyph, classes = "", disabled = false) =>
  `<button type="button" class="btn ${classes}" data-action="${name}" ${disabled ? "disabled" : ""}>${glyph ? icon(glyph, 16) : ""}${safe(title)}</button>`;
const heading = (title, desc, tail = "") => `<div class="heading"><div><h1>${safe(title)}</h1><p>${safe(desc)}</p></div>${tail}</div>`;
const panelHead = (title, desc = "", controls = "") => `<div class="panel-head"><div><h2>${safe(title)}</h2>${desc ? `<p>${safe(desc)}</p>` : ""}</div>${controls}</div>`;
const empty = (message) => `<p class="list-empty">${safe(message)}</p>`;
const json = (data) => safe(JSON.stringify(data, null, 2));

async function api(path, payload, method = "POST") {
  const options = payload === undefined ? {} : { method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload) };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

async function refresh(id = state.project?.id, save = false) {
  if (!id) {
    state.projects = await api("/api/projects");
    id = state.projects[0]?.id;
  }
  if (id) {
    const [project, records] = await Promise.all([api("/api/projects/" + id), api("/api/projects/" + id + "/records")]);
    if (!save && state.project?.id && state.project.id !== id) return;
    state.project = project;
    state.records = records;
    if (save) localStorage.setItem("research-genius-project", id);
  } else {
    state.project = null;
    state.records = [];
  }
}

const statusMessage = (message) => {
  notice.textContent = message;
  notice.classList.add("visible");
  clearTimeout(statusMessage.timer);
  statusMessage.timer = setTimeout(() => notice.classList.remove("visible"), 4200);
};

function sidebar() {
  const navItem = ([page, label, glyph]) => `<button class="nav-item ${state.page === page ? "active" : ""}" type="button" data-go="${page}"
     ${state.page === page ? 'aria-current="page"' : ""}>${icon(glyph, 18)}<span>${label}</span>
     ${page === "decisions" && pending().length ? `<span class="nav-count">${pending().length}</span>` : ""}</button>`;
  const live = state.project?.mode === "live";
  return `<aside class="sidebar ${state.menu ? "open" : ""}" aria-label="Workspace navigation">
      <a class="brand" href="/" data-go="overview"><span class="brand-mark">${icon("orbit", 22)}</span>
        <span><strong>ResearchGenius</strong><small>Research lab</small></span></a>
      <div class="nav-label">Workspace</div><nav class="nav-group">${nav.slice(0, 5).map(navItem).join("")}</nav>
      <div class="nav-label">System</div><nav class="nav-group">${nav.slice(5).map(navItem).join("")}</nav>
      <div class="sidebar-bottom"><div class="mode-box">${icon(live ? "shield" : "flask", 16)}
        <div><strong>${live ? "Live model mode" : "Demo mode"}</strong><span>${live ? "Configured provider routes" : "Simulated agents · Local experiments"}</span></div>
      </div></div>
    </aside>`;
}

function header() {
  const current = nav.find(([key]) => key === state.page)?.[1] || "Overview";
  const p = state.project;
  let round = "";
  if (p?.state === "active") round = btn("round", running() ? "Round running" : "Run round", running() ? "cycle" : "play",
    "primary", Boolean(running() || pending().length || p.rounds.length >= p.config.max_rounds));
  if (p?.state === "awaiting_approval") round = btn("approve", "Approve plan", "check", "primary");
  if (p?.state === "stopped") round = btn("resume", "Resume", "play", "primary", running());
  return `<header class="topbar"><div class="crumb">
    <button class="btn square mobile-toggle" data-action="menu" aria-label="Toggle navigation" aria-expanded="${state.menu}">${icon("menu")}</button>
    <span>Workspace</span>${icon("chevron", 14)}<strong>${current}</strong></div><div class="header-actions">
    ${btn("new", "New project", "plus")}${round}</div></header>`;
}

function stateAlert() {
  const project = state.project;
  if (project.state === "planning") return '<div class="alert"><span>The lead is preparing the initial lane plan.</span></div>';
  if (project.state === "draft") return `<div class="alert"><span>${safe(project.plan_error || "This project needs a lane plan.")}</span>${btn("plan", "Retry planning", "cycle")}</div>`;
  if (project.state === "awaiting_approval") return `<div class="alert"><span>Review the proposed lanes before starting research.</span><button class="btn" data-go="lanes">Review lanes</button></div>`;
  if (project.state === "stopped") return '<div class="alert"><span>Research is paused. Saved records and decisions remain available.</span></div>';
  return "";
}

function metric(title, value, detail, glyph, color = "", page = "") {
  const tag = page ? "button" : "article";
  return `<${tag} class="metric${page ? ' metric-link" type="button" data-go="' + page : ''}">
    <span class="metric-top"><span class="metric-icon ${color}">${icon(glyph, 16)}</span>${title}</span>
    <strong>${fmt(value)}</strong><small>${safe(detail)}</small></${tag}>`;
}

function laneRow(lane) {
  const [glyph, color] = laneIcons[(lane.position - 1) % laneIcons.length];
  return `<button type="button" class="lane-row" data-lane="${safe(lane.id)}"><span class="lane-cell">
    <span class="row-icon ${color}">${icon(glyph, 16)}</span><span class="ellipsis"><strong>${safe(lane.name)}</strong>
    <span>${safe(lane.objective)}</span></span></span>${chip(lane.status)}${icon("chevron", 14)}</button>`;
}

function overview() {
  const p = state.project;
  const completed = p.rounds.filter((round) => round.state === "completed").length;
  const promising = p.lanes.filter((lane) => lane.status === "promising").length;
  const terminated = p.lanes.filter((lane) => lane.status === "terminated").length;
  const experiment = p.experiments.find((item) => item.result.observation?.distribution);
  const data = experiment?.result.observation;
  const rounds = p.rounds[0];
  const discoveries = rounds?.summary?.finding;
  const projectSelector = `<select class="project-select" aria-label="Select project" id="project-select">${state.projects.map((project) =>
    `<option value="${safe(project.id)}" ${project.id === p.id ? "selected" : ""}>${safe(project.title)}</option>`).join("")}</select>`;
  const activeProjects = state.projects.filter((project) => project.id === p.id ? p.state === "active" : project.state === "active").length;
  return heading("Research overview", "Track parallel research, inspect the evidence, and direct the next round.", projectSelector) + stateAlert() +
    `<section class="hero" aria-label="Selected research project"><div class="hero-copy">
      <div class="hero-top"><span class="hero-label">Current project</span>${chip(p.state)}</div>
      <h2>${safe(p.title)}</h2><p>${safe(p.question)}</p>
      <div class="hero-meta"><span>${icon("math", 16)} Mathematics</span><span>${icon("cycle", 16)} ${p.config.auto ? "Every " + p.config.interval + " min" : "Manual rounds"}</span>
        ${rounds ? `<span>${icon("clock", 16)} Round ${rounds.number} · ${word(rounds.state)}</span>` : ""}</div>
      </div><canvas id="hero-plot" aria-hidden="true"></canvas></section>
    <section class="metrics" aria-label="Research metrics">
      ${metric("Research lanes", p.lanes.length, promising + " promising · " + terminated + " terminated", "lanes")}
      ${metric("Active agents", p.active_agents, state.project.mode === "demo" ? "Simulated roles" : "In-flight model tasks", "activity", "blue")}
      ${metric("Completed rounds", completed, activeProjects + " active project" + (activeProjects === 1 ? "" : "s"), "cycle", "green")}
      ${metric("Pending decisions", pending().length, "Researcher review", "decision", "amber", "decisions")}
    </section>
    <div class="grid"><div class="stack">
      <section class="panel">${panelHead("Research lanes", "Parallel approaches to the current question",
        '<button class="btn ghost" data-go="lanes">View all lanes</button>')}
        ${p.lanes.length ? `<div class="lane-list">${p.lanes.slice(0, 5).map(laneRow).join("")}</div>
          <div class="panel-foot"><span>Showing ${Math.min(5, p.lanes.length)} of ${p.lanes.length} lanes</span></div>` : empty("The lane plan will appear here.")}</section>
      <section class="panel">${panelHead("Latest activity", "Audited work across the project",
        '<button class="btn ghost" data-go="activity">View activity</button>')}
        ${recordList(state.records.slice(0, 4))}</section>
    </div><div class="stack">
      <section class="panel">${panelHead("Experimental evidence", data ? "Prime gap frequency" : "Saved computational observations",
        data ? chip("done", "Executed") : "")}
        ${data ? `<div class="panel-body"><canvas id="evidence-chart" role="img"
          aria-label="Counts for the smallest prime gaps in the sample. View the experiment for exact counts."></canvas>
          <p class="chart-note">${fmt(data.pairs)} consecutive pairs up to ${fmt(data.limit)}. 
            <button class="btn ghost" data-experiment="${experiment.id}">View experiment</button></p></div>` :
          empty("Completed experiments will appear here.")}
        ${discoveries ? `<div class="discover"><span class="row-icon">${icon("spark", 16)}</span><div><strong>Latest round finding</strong>
          <p>${safe(discoveries)}</p></div></div>` : ""}</section>
      <section class="panel">${panelHead("API usage", "Project lifetime",
        '<button class="btn ghost" data-go="settings">Settings</button>')}<div class="panel-body">
        ${usageView(p)}${p.state === "active" ? btn("stop", "Pause research", "pause", "ghost") : ""}</div></section>
    </div></div>`;
}

function usageView(p) {
  const estimate = "$" + p.usage.cost.toFixed(4) + (p.usage.unpriced ? " + unknown" : "");
  return `<dl class="kv"><div><dt>Model calls</dt><dd>${fmt(p.usage.calls)}</dd></div>
  <div><dt>Reported tokens</dt><dd>${fmt(p.usage.input_tokens + p.usage.output_tokens)}</dd></div>
  <div><dt>Estimated cost</dt><dd>${estimate}</dd></div></dl>`;
}

function graph(lanes) {
  const counts = {};
  for (const record of state.records) {
    if (!record.lane_id || record.status !== "done") continue;
    counts[record.lane_id] = (counts[record.lane_id] || 0) + 1;
  }
  return `<div class="lead-node">${icon("orbit", 20)}<strong>Lead Research Agent</strong><span>${lanes.length} research directions</span></div>
    <div class="graph-stem"></div><div class="graph-area">${lanes.map((lane) => `<button class="graph-node" data-lane="${lane.id}">
      <strong>${safe(lane.name)}</strong>${chip(lane.status)}<small>${counts[lane.id] || 0} records
      ${lane.merged_into ? " · Merged into " + safe(laneById(lane.merged_into)?.name) : lane.parent ? " · From " + safe(laneById(lane.parent)?.name) : ""}</small></button>`).join("")}</div>`;
}

function lanesPage() {
  const p = state.project, lane = laneById(state.lane);
  if (lane) return laneDetail(lane);
  const statuses = [...new Set(p.lanes.map((item) => item.status))];
  const lanes = p.lanes.filter((item) => !state.status || item.status === state.status);
  return heading("Research lanes", "Follow each independent approach from the lead agent to the evidence.") + stateAlert() +
    `<section class="panel full">${panelHead("Lane map", "Each lane links to its agents, outputs, and decisions.")}
      <div class="panel-body">${p.lanes.length ? graph(p.lanes) : empty("No lanes planned yet.")}</div></section>
    <section class="panel">${panelHead("All lanes", "", `<select id="lane-status" aria-label="Filter lanes by status">
      <option value="">All statuses</option>${statuses.map((status) => `<option value="${safe(status)}" ${state.status === status ? "selected" : ""}>${safe(word(status))}</option>`).join("")}</select>`)}
      <div class="lane-list">${lanes.map(laneRow).join("") || empty("No lanes match that status.")}</div></section>`;
}

function laneDetail(lane) {
  const p = state.project;
  const records = state.records.filter((record) => record.lane_id === lane.id);
  const roles = Object.keys(state.registry.roles).filter((name) => name !== "lead");
  const artifacts = p.experiments.filter((artifact) => artifact.lane_id === lane.id);
  const decisions = p.decisions.filter((decision) => decision.lane_id === lane.id);
  const canDecide = ["active", "stopped", "awaiting_approval"].includes(p.state) && !inactiveLanes.has(lane.status) && !running();
  return `<button class="btn ghost" data-go="lanes">All research lanes</button>` +
    heading(lane.name, lane.objective, chip(lane.status)) + `<div class="grid"><div class="stack">
      <section class="panel">${panelHead("Lane research records", "Hypotheses, arguments, reviews, references, and outcomes.")}
        ${recordList(records)}</section></div><div class="stack">
      <section class="panel">${panelHead("Research direction")}<div class="panel-body form-grid">
        ${lane.parent ? `<p class="details-text">Parent lane <button class="btn ghost" data-lane="${lane.parent}">${safe(laneById(lane.parent)?.name)}</button></p>` : ""}
        ${lane.merged_into ? `<p class="details-text">Merged into <button class="btn ghost" data-lane="${lane.merged_into}">${safe(laneById(lane.merged_into)?.name)}</button></p>` : ""}
        <div class="tagline">${roles.map((role) => chip("", roleName(role))).join("") || "No agent records yet."}</div>
        ${canDecide ? btn("direct", "Direct this lane", "decision") : ""}
      </div></section>
      <section class="panel">${panelHead("Experiments")}<div class="panel-body">${artifacts.map(artifactCard).join("") || empty("No experiment artifacts attached.")}</div></section>
      <section class="panel">${panelHead("Decision history")}<div class="panel-body">${decisions.map(decisionCard).join("") || empty("No decisions for this lane yet.")}</div></section>
      </div></div>`;
}

function external(url) {
  try {
    const parsed = new URL(url);
    return ["https:", "http:"].includes(parsed.protocol) ? parsed.href : "";
  } catch { return ""; }
}

function recordRow(record) {
  const output = record.output;
  const glyph = record.kind.includes("experiment") ? "flask" : record.role === "researcher" ? "decision" :
    record.role === "lead" ? "orbit" : record.role === "literature" ? "book" : "activity";
  const color = record.status === "error" ? "amber" : "";
  const lane = laneById(record.lane_id);
  const model = record.provider === "demo" ? "Simulated" : record.provider === "system" ? "Workflow" : word(record.provider) + " · " + record.model;
  const title = typeof output.finding === "string" ? output.finding : roleName(record.role) + " · " + word(record.status);
  const references = Array.isArray(output.references) ? output.references.filter((item) => external(item?.url)) : [];
  return `<details class="record" data-record="${record.id}"><summary><span class="row-icon ${color}">${icon(glyph, 16)}</span><span>
      <strong class="record-title">${safe(title)}</strong><small class="record-sub">${safe(roleName(record.role))} · ${safe(model)}
      ${lane ? " · " + safe(lane.name) : ""} · ${time(record.updated)}</small></span>${chip(record.status)}</summary>
      <div class="record-view"><div class="tagline">${chip(record.verification)}
      ${record.round_id ? chip("", "Round " + (state.project.rounds.find((round) => round.id === record.round_id)?.number || "")) : ""}</div>
      ${references.length ? `<ul>${references.map((ref) => `<li><a href="${safe(external(ref.url))}" target="_blank" rel="noopener noreferrer">${safe(ref.title)}</a>
        <br><small>${safe([ref.authors?.join(", "), ref.year, ref.source, ref.doi].filter(Boolean).join(" · "))}</small></li>`).join("")}</ul>` : ""}
      ${typeof output.experiment === "string" && state.project.experiments.some((item) => item.id === output.experiment) ?
        `<button class="btn" data-experiment="${safe(output.experiment)}">${icon("flask", 16)} View experiment</button>` : ""}
      <details><summary>Inputs and outputs</summary><pre>${json({ input: record.input, output: record.output })}</pre></details></div></details>`;
}

function recordList(records, blank = "No research records yet.") {
  return records.length ? `<div class="record-list">${records.map(recordRow).join("")}</div>` : empty(blank);
}

function artifactCard(artifact) {
  return `<article class="experiment-card"><div class="tagline"><h3>${safe(artifact.name)}</h3>${chip(artifact.state)}</div>
    <p class="details-text">${safe(artifact.result.environment || "Source and parameters on file")}</p>
    <div class="actions"><button class="btn" data-experiment="${artifact.id}">Inspect artifact</button></div></article>`;
}

function timelinePage() {
  const reversed = [...state.records].reverse();
  return heading("Round timeline", "Trace the project from initial planning to its latest research decisions.",
    btn("export", "Export history", "download")) +
    `<section class="panel full">${panelHead("Round reports")}${state.project.rounds.map((round) => `<div class="panel-body"><article class="decision-card">
       <div class="tagline"><h3>Round ${round.number}</h3>${chip(round.state)}<small>${time(round.started)}</small></div>
       <p class="details-text">${safe(round.summary.finding || "The synthesis will appear here after the round.")}</p>
       ${Array.isArray(round.summary.open_questions) && round.summary.open_questions.length ?
         `<ul class="details-text">${round.summary.open_questions.map((note) => `<li>${safe(note)}</li>`).join("")}</ul>` : ""}
       </article></div>`).join("") || empty("Run the first round after approving the initial lane plan.")}</section>
    <section class="panel timeline">${panelHead("Chronological record")}${recordList(reversed)}</section>`;
}

function filtered() {
  const term = state.query.trim().toLowerCase();
  return state.records.filter((record) =>
    (!state.verification || record.verification === state.verification) &&
    (!term || JSON.stringify([record.role, roleName(record.role), laneById(record.lane_id)?.name, record.input, record.output]).toLowerCase().includes(term)));
}

function knowledgePage() {
  return heading("Knowledge base", "Search recorded evidence, hypotheses, arguments, and unresolved questions.",
    btn("export", "Export history", "download")) +
    `<section class="panel full">${panelHead("Research memory")}<div class="panel-body">
      <div class="toolbar"><input type="search" id="query" aria-label="Search research records" placeholder="Search research records" value="${safe(state.query)}">
        <select id="verification" aria-label="Filter by scientific status"><option value="">All scientific statuses</option>
          ${["established", "supported", "speculative", "contradicted", "unresolved"].map((type) =>
            `<option value="${type}" ${state.verification === type ? "selected" : ""}>${word(type)}</option>`).join("")}</select></div></div>
      <div id="search-results">${recordList(filtered(), "No matching research records.")}</div></section>
    <section class="panel">${panelHead("Experiment archive")}<div class="panel-body">
      ${state.project.experiments.map(artifactCard).join("") || empty("No experiments saved yet.")}</div></section>`;
}

function decisionCard(decision) {
  const lane = laneById(decision.lane_id);
  const details = decision.details;
  return `<article class="decision-card"><div class="tagline"><h3>${safe(word(decision.action))} · ${safe(lane?.name)}</h3>
    ${chip(decision.state)}</div>${details.note ? `<p class="details-text">${safe(details.note)}</p>` : ""}
    ${details.title ? `<p class="details-text"><strong>${safe(details.title)}</strong> · ${safe(details.objective)}</p>` : ""}
    ${details.target ? `<p class="details-text">Merge target · ${safe(laneById(details.target)?.name)}</p>` : ""}
    ${details.researcher_note ? `<p class="details-text">Researcher note · ${safe(details.researcher_note)}</p>` : ""}
    ${decision.state === "pending" ? `<div class="actions"><button class="btn primary" data-resolve="${decision.id}" data-outcome="approve">${icon("check", 16)} Approve</button>
      <button class="btn" data-resolve="${decision.id}" data-outcome="reject">Reject</button></div>` : ""}</article>`;
}

function decisionsPage() {
  const queue = pending();
  const past = state.project.decisions.filter((item) => item.state !== "pending");
  return heading("Research decisions", "Review the lead agent’s proposals and record your direction.") + stateAlert() +
    `<section class="panel full">${panelHead("Pending review", queue.length ? queue.length + " proposals to resolve before the next round" : "")}
      <div class="panel-body">${queue.map(decisionCard).join("") || empty("You’re up to date.")}</div></section>
    <section class="panel">${panelHead("Resolved decisions")}<div class="panel-body">
      ${past.map(decisionCard).join("") || empty("Resolved proposals and direct lane decisions will appear here.")}</div></section>`;
}

function activityPage() {
  const p = state.project;
  const order = ["running", "error"];
  const score = (record) => order.includes(record.status) ? order.indexOf(record.status) : 2;
  const records = state.records.filter((record) => record.role !== "researcher").sort((a, b) => score(a) - score(b));
  return heading("Agent activity", "Inspect task assignments, provider calls, reviews, and errors.",
    running() ? chip("running", "Round running") : "") +
    `<div class="grid"><div class="stack"><section class="panel">${panelHead("Activity stream", p.active_agents + " tasks in progress")}
       ${recordList(records)}</section></div><div class="stack">
       <section class="panel">${panelHead("Usage")}${'<div class="panel-body">' + usageView(p) + '</div>'}</section>
       </div></div>`;
}


function settingsPage() {
  const p = state.project;
  const fields = [
    ["interval", "Round interval (minutes)", 1, 1440], ["concurrency", "Parallel lanes", 1, 8],
    ["max_rounds", "Maximum rounds", 1, 100], ["max_lanes", "Maximum total lanes", p.config.lanes, 100],
    ["max_calls", "Maximum project API calls", 1, 20000], ["max_tokens", "Maximum project tokens", 1000, 100000000],
    ["output_tokens", "Output tokens per call", 256, 8000], ["runtime", "Round runtime (seconds)", 10, 3600]
  ];
  const entries = Object.entries(state.registry.models);
  return heading("Model settings", "Assign providers by role and set scheduling and usage limits.") +
    `<div class="grid"><div class="stack"><section class="panel">${panelHead("Project settings")}
      <form id="settings-form" class="panel-body form-grid"><label class="checkline"><input type="checkbox" name="auto" ${p.config.auto ? "checked" : ""}> Run automatically between reviews</label>
      <div class="form-columns">${fields.map(([key, title, min, max]) => `<label class="field">${title}
        <input name="${key}" type="number" min="${min}" max="${max}" value="${p.config[key]}" required></label>`).join("")}
        <label class="field">Estimated cost cap (USD)<input name="max_cost" type="number" min="0" max="100000" step="0.0001"
          value="${p.config.max_cost ?? ""}" placeholder="No cap"></label></div>
      <div class="actions"><button class="btn primary" ${running() || p.state === "planning" ? "disabled" : ""}>${icon("check", 16)} Save settings</button>
      ${p.state === "active" ? btn("stop", "Pause research", "pause") : ""}</div></form></section>
      <section class="panel">${panelHead("Model routing", "Assign up to three model aliases per specialist for output comparison. Lead uses one.")}
      <form id="routes-form" class="panel-body form-grid">
      ${entries.length ? Object.entries(state.registry.roles).map(([role, label]) => {
        const existing = (p.routes[role] || []).join(", ");
        const inherited = (state.registry.routes[role] || p.routes.lead || state.registry.routes.lead || []).join(", ");
        return `<label class="field">${safe(label)}<input name="${role}" value="${safe(existing)}" placeholder="${safe(inherited || "Default route")}"></label>`;
      }).join("") + `<div class="actions"><button class="btn primary" ${running() || p.state === "planning" ? "disabled" : ""}>${icon("check", 16)} Save routes</button></div>`
       : '<p class="details-text">Add model aliases in models.json and restart the server to enable model routing.</p>'}
      </form></section></div><div class="stack">
      <section class="panel">${panelHead("Capability registry", state.worker ? "Docker experiment worker enabled" : "Bundled experiments available")}
        <div class="panel-body">${entries.map(([alias, entry]) => `<article class="model-card">
          <div class="tagline"><h3>${safe(alias)}</h3>${chip(entry.configured ? "active" : "", entry.configured ? "Endpoint configured" : "Setup required")}</div>
          <p class="details-text">${safe(entry.provider)} · ${safe(entry.model)}</p>
          <p class="form-help">${safe([
            entry.capabilities?.join?.(", "), entry.context ? fmt(entry.context) + " context tokens" : "",
            entry.tools != null ? "Tool support " + (entry.tools ? "declared" : "unavailable") : "",
            entry.input_per_million != null ? "$" + entry.input_per_million + " input / M" : "",
            entry.output_per_million != null ? "$" + entry.output_per_million + " output / M" : "",
            entry.strengths, entry.preferences
          ].filter(Boolean).join(" · "))}</p>
        </article>`).join("") || empty("No server models configured.")}</div></section>
      <section class="panel">${panelHead("Project usage")}<div class="panel-body">${usageView(p)}</div></section>
      </div></div>`;
}

const pages = { overview, lanes: lanesPage, timeline: timelinePage, knowledge: knowledgePage,
  decisions: decisionsPage, activity: activityPage, settings: settingsPage };

function render() {
  const scroll = window.scrollY;
  const expanded = [...app.querySelectorAll(".record[open]")].map((element) => element.dataset.record);
  const focused = document.activeElement;
  const previousId = focused?.id;
  const previousAction = focused?.dataset?.action;
  const body = state.project ? pages[state.page]() : heading("Research overview", "Start a mathematics project or run the prime gap demonstration.") +
    `<section class="panel no-project"><h2>Create a research project</h2>
    <p>Define a question and review a proposed plan before exploration begins.</p>${btn("new", "New project", "plus", "primary")}</section>`;
  app.innerHTML = `<div class="shell">${sidebar()}<div class="workspace">${header()}<main class="main" id="workspace-main">${body}</main></div></div>`;
  for (const element of app.querySelectorAll(".record")) if (expanded.includes(element.dataset.record)) element.open = true;
  draw();
  if (!dialog.open && previousId && previousId !== "workspace-main") document.getElementById(previousId)?.focus({ preventScroll: true });
  if (!dialog.open && previousAction && focused?.closest("#app") == null) {
    app.querySelectorAll("[data-action]").forEach((element) => {
      if (element.dataset.action === previousAction && document.activeElement === document.body) element.focus({ preventScroll: true });
    });
  }
  window.scrollTo(0, scroll);
}

function plotContext(canvas) {
  const { width, height } = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.round(width * ratio));
  canvas.height = Math.max(1, Math.round(height * ratio));
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  return { ctx, width, height };
}

function drawHero(canvas) {
  const {ctx, width, height} = plotContext(canvas);
  const cx = width * 0.65, cy = height * 0.52, field = Math.min(width, height * 1.32);
  ctx.strokeStyle = "#8b64de20";
  for (let i = 9; i < width; i += 19) {
    for (let j = 10; j < height; j += 19) {
      ctx.fillStyle = i / width > 0.55 ? "#7149c62d" : "#7149c612";
      ctx.fillRect(i, j, 1.4, 1.4);
    }
  }
  for (const rotation of [-0.5, 0.48, 1.02]) {
    ctx.strokeStyle = "#a180e077";
    ctx.beginPath();
    ctx.ellipse(cx, cy, field * 0.47, field * 0.19, rotation, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.strokeStyle = "#ad93e79c";
  ctx.setLineDash([3,4]);
  ctx.beginPath();
  ctx.arc(cx, cy, field * 0.4, 0, Math.PI * 2);
  ctx.stroke();
  ctx.setLineDash([]);
  const positions = [[-.39,.24],[-.44,-.07],[-.12,-.39],[.21,-.31],[.39,-.19],[.42,.22],
    [.18,.34],[-.17,.31],[-.28,-.23],[.29,.08]];
  state.project.lanes.slice(0, 10).forEach((lane, index) => {
    const [x, y] = positions[index], px = cx + x * field, py = cy + y * field;
    ctx.strokeStyle = "#8966d25e";
    ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(px, py); ctx.stroke();
    ctx.fillStyle = lane.status === "promising" ? "#8151e4" : "#a68ce7";
    ctx.beginPath(); ctx.arc(px, py, index % 3 === 0 ? 4.8 : 3.3, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = "#f6edff"; ctx.stroke();
  });
  ctx.fillStyle = "#a77cf039";
  ctx.beginPath(); ctx.arc(cx, cy, 19, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = "#fff";
  ctx.beginPath(); ctx.arc(cx, cy, 12, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = "#7e50d8"; ctx.lineWidth = 1.5;
  for (let i = 0; i < 4; i++) {
    const theta = i * Math.PI / 4;
    const x = Math.cos(theta) * 6, y = Math.sin(theta) * 6;
    ctx.beginPath(); ctx.moveTo(cx - x, cy - y); ctx.lineTo(cx + x, cy + y); ctx.stroke();
  }
}

function drawChart(canvas) {
  const observation = state.project.experiments.find((item) => item.result.observation?.distribution)?.result.observation;
  if (!observation) return;
  const {ctx, width, height} = plotContext(canvas);
  const left = 32, top = 13, bottom = height - 23, right = width - 4;
  const values = observation.distribution.slice(0, width < 270 ? 9 : 12);
  const max = Math.max(...values.map((value) => value.count));
  const step = Math.max(10, Math.ceil(max / 30) * 10), ceiling = step * 3;
  ctx.font = '11px "Segoe UI", system-ui';
  ctx.textAlign = "right";
  for (let i = 0; i <= 3; i++) {
    const y = bottom - (bottom - top) * i / 3;
    ctx.strokeStyle = "#eeeaf4";
    ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(right, y); ctx.stroke();
    ctx.fillStyle = "#6f667c"; ctx.fillText(String(step * i), left - 6, y + 3);
  }
  const w = (right - left) / values.length;
  ctx.textAlign = "center";
  for (const [index, value] of values.entries()) {
    const x = left + index * w + w * 0.16, h = Math.max(1, (bottom - top) * value.count / ceiling);
    ctx.fillStyle = value.count === max ? "#7151dc" : "#b8a0f2";
    ctx.beginPath();
    ctx.roundRect(x, bottom - h, w * 0.68, h, [Math.min(3, h / 2), Math.min(3, h / 2), 0, 0]);
    ctx.fill();
    ctx.fillStyle = "#6a6176"; ctx.fillText(String(value.gap), x + w * 0.34, height - 6);
  }
}

function draw() {
  const hero = document.querySelector("#hero-plot"), chart = document.querySelector("#evidence-chart");
  if (hero) drawHero(hero);
  if (chart) drawChart(chart);
}
window.addEventListener("resize", draw);

function navigate(page, lane = null) {
  state.page = page;
  state.lane = lane;
  state.menu = false;
  render();
  window.scrollTo(0, 0);
  const main = document.getElementById("workspace-main");
  main?.setAttribute("tabindex", "-1");
  main?.focus({ preventScroll: true });
}

function modal(title, body) {
  const previouslyFocused = document.activeElement;
  dialog.innerHTML = `<div class="dialog-head"><h2 id="dialog-heading">${safe(title)}</h2>
    <button type="button" class="btn square" data-action="close" aria-label="Close">${icon("close", 16)}</button></div>
    <div class="dialog-body">${body}<p class="error" id="dialog-error" role="alert"></p></div>`;
  if (!dialog.open) {
    dialog.showModal();
    dialog.addEventListener("close", () => {
      if (previouslyFocused?.isConnected) previouslyFocused.focus();
      else app.querySelector('[data-action="new"]')?.focus();
    }, {once: true});
  }
}

function newProject() {
  modal("New research project", `<form class="form-grid" id="new-project">
    <label class="field">Project title<input name="title" maxlength="120" required></label>
    <label class="field">Research question<textarea name="question" maxlength="2400" required></textarea></label>
    <label class="field">Constraints<textarea name="constraints" maxlength="2000" placeholder="Assumptions, bounds, or methods to prioritize"></textarea></label>
    <div class="form-columns"><label class="field">Domain<select name="domain"><option value="mathematics">Mathematics</option></select></label>
      <label class="field">Initial lanes<input name="lanes" type="number" min="1" max="10" value="10" required></label>
      <label class="field">Agent mode<select name="mode"><option value="demo">Demo · simulated</option><option value="live">Live · providers</option></select></label>
      <label class="field">Lead model alias<select name="lead"><option value="">Server default</option>${Object.keys(state.registry.models).map((name) =>
        `<option value="${safe(name)}">${safe(name)}</option>`).join("")}</select></label></div>
    <label class="checkline"><input name="example" type="checkbox"> Use the bundled prime gaps example</label>
    <div class="actions"><button class="btn primary">${icon("plus", 16)} Create project</button></div>
  </form>`);
}

function directDecision() {
  const lane = laneById(state.lane);
  const actions = state.project.state === "awaiting_approval" ? ["revise"] : ["continue", "split", "merge", "experiment", "literature", "resources", "escalate", "revise", "complete", "terminate"];
  modal("Direct " + lane.name, `<form class="form-grid" id="direct-form">
    <label class="field">Action<select name="action" id="direct-action">${actions.map((action) => `<option value="${action}">${safe(word(action))}</option>`).join("")}</select></label>
    <label class="field" id="target-field" hidden>Merge target<select name="target"><option value="">Choose a lane</option>
      ${state.project.lanes.filter((item) => item.id !== lane.id && !inactiveLanes.has(item.status)).map((item) =>
        `<option value="${item.id}">${safe(item.name)}</option>`).join("")}</select></label>
    <div class="form-grid" id="split-fields" ${actions[0] === "revise" ? "" : "hidden"}><label class="field">Lane title<input name="title" maxlength="70" value="${actions[0] === "revise" ? safe(lane.name) : ""}"></label>
      <label class="field">Objective<textarea name="objective" maxlength="600">${actions[0] === "revise" ? safe(lane.objective) : ""}</textarea></label></div>
    <label class="field">Researcher note<textarea name="note" maxlength="1200"></textarea></label>
    <div class="actions"><button class="btn primary">Record decision</button></div></form>`);
}

function resolveDecision(id, outcome) {
  const proposal = pending().find((item) => item.id === id);
  if (!proposal) return;
  modal(word(outcome) + " proposal", `<form class="form-grid" id="review-form" data-id="${id}" data-outcome="${outcome}">
    <p class="details-text">${safe(word(proposal.action))} · ${safe(laneById(proposal.lane_id)?.name)}</p>
    <label class="field">Researcher note<textarea name="note" maxlength="1200"></textarea></label>
    <div class="actions"><button class="btn primary">${safe(word(outcome))} proposal</button></div></form>`);
}

async function inspectArtifact(id) {
  const artifact = await api(projectPath("/experiments/" + id));
  modal(artifact.name, `<div class="tagline">${chip(artifact.state)}<span class="form-help">${safe(artifact.result.environment || "Saved source")}</span></div>
    <p class="details-text">SHA-256 <code>${safe(artifact.digest)}</code></p>
    <details open><summary>Source</summary><pre>${safe(artifact.source)}</pre></details>
    <details><summary>Parameters</summary><pre>${json(artifact.params)}</pre></details>
    <details><summary>Execution result</summary><pre>${json(artifact.result)}</pre></details>
    ${artifact.state === "awaiting_approval" ? (state.worker ?
      `<form id="approval-form" data-id="${artifact.id}" data-digest="${artifact.digest}">
        <button class="btn primary">Approve exact source for next round</button></form>` :
      '<p class="form-help">Enable the Docker worker to approve and execute this artifact.</p>') : ""}`);
}

async function exportHistory() {
  const snapshot = await api(projectPath("/export"));
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(snapshot, null, 2)], {type: "application/json"}));
  link.download = "researchgenius-" + snapshot.id + ".json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function mutate(callback, message, close = false) {
  if (state.busy) return;
  state.busy = true;
  try {
    await callback();
    if (close) dialog.close();
    await refresh();
    render();
    if (message) statusMessage(message);
  } catch (error) {
    if (dialog.open) dialog.querySelector("#dialog-error").textContent = error.message;
    else statusMessage(error.message);
  } finally {
    state.busy = false;
  }
}

document.addEventListener("click", async (event) => {
  const el = event.target.closest("button,a[data-go]");
  if (!el) return;
  if (el.dataset.go) {
    event.preventDefault();
    navigate(el.dataset.go);
  } else if (el.dataset.lane) {
    navigate("lanes", el.dataset.lane);
  } else if (el.dataset.experiment) {
    try { await inspectArtifact(el.dataset.experiment); } catch (error) { statusMessage(error.message); }
  } else if (el.dataset.resolve) {
    resolveDecision(el.dataset.resolve, el.dataset.outcome);
  } else {
    const action = el.dataset.action;
    if (action === "menu") { state.menu = !state.menu; render(); }
    if (action === "new") newProject();
    if (action === "direct") directDecision();
    if (action === "close") dialog.close();
    if (action === "export") {
      try { await exportHistory(); } catch (error) { statusMessage(error.message); }
    }
    const messages = { round: "Research round queued.", approve: "Initial lane plan approved.", plan: "Planning queued.",
      stop: "Research paused.", resume: "Research resumed." };
    if (messages[action]) await mutate(() => api(projectPath("/" + action), {}), messages[action]);
  }
});

document.addEventListener("change", async (event) => {
  const el = event.target;
  if (el.id === "project-select") {
    const id = el.value;
    await mutate(async () => {
      await refresh(id, true);
      state.lane = null;
      state.status = "";
    });
  }
  if (el.id === "lane-status") { state.status = el.value; render(); }
  if (el.id === "verification") { state.verification = el.value; document.querySelector("#search-results").innerHTML = recordList(filtered(), "No matching research records."); }
  if (el.id === "direct-action") {
    dialog.querySelector("#target-field").hidden = el.value !== "merge";
    dialog.querySelector("#split-fields").hidden = !["split", "revise"].includes(el.value);
    if (el.value === "revise") {
      const lane = laneById(state.lane);
      el.form.elements.title.value = lane.name;
      el.form.elements.objective.value = lane.objective;
    }
  }
  if (el.name === "example" && el.form?.id === "new-project" && el.checked) {
    el.form.elements.title.value ||= "Prime gap patterns";
    el.form.elements.question.value = "How do gaps between consecutive primes behave as the search range grows?";
    el.form.elements.mode.value = "demo";
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id !== "query") return;
  state.query = event.target.value;
  document.querySelector("#search-results").innerHTML = recordList(filtered(), "No matching research records.");
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(form));
  if (form.id === "new-project") {
    const params = { title: fields.title, question: fields.question, constraints: fields.constraints, domain: fields.domain,
      mode: fields.mode, lanes: Number(fields.lanes), example: fields.example ? "primes" : "",
      routes: fields.lead ? {lead: [fields.lead]} : {} };
    await mutate(async () => {
      const result = await api("/api/projects", params);
      state.projects = await api("/api/projects");
      await refresh(result.id, true);
      state.page = "overview"; state.lane = null; state.status = "";
      window.scrollTo(0, 0);
    }, "Project created. Preparing the lane plan.", true);
  }
  if (form.id === "direct-form") {
    await mutate(() => api(projectPath("/decisions"), {...fields, lane: state.lane}), "Research decision saved.", true);
  }
  if (form.id === "review-form") {
    await mutate(() => api(projectPath("/decisions"), {id: form.dataset.id, outcome: form.dataset.outcome, note: fields.note}),
      "Research decision saved.", true);
  }
  if (form.id === "approval-form") {
    await mutate(() => api(projectPath("/experiments/" + form.dataset.id + "/approve"), { digest: form.dataset.digest }),
      "Source approved for the next round.", true);
  }
  if (form.id === "settings-form") {
    const limits = Object.fromEntries(Object.entries(fields).filter(([key]) => !["auto", "max_cost"].includes(key)).map(([key, value]) => [key, Number(value)]));
    await mutate(() => api(projectPath("/settings"), {...limits, auto: Boolean(fields.auto), max_cost: fields.max_cost === "" ? null : Number(fields.max_cost)}, "PATCH"),
      "Project settings saved.");
  }
  if (form.id === "routes-form") {
    const routes = Object.fromEntries(Object.entries(fields).map(([role, value]) => [role, value.split(",").map((v) => v.trim()).filter(Boolean)]));
    await mutate(() => api(projectPath("/settings"), {routes}, "PATCH"), "Model routes saved.");
  }
});

async function boot() {
  try {
    const [projects, registry, health] = await Promise.all([api("/api/projects"), api("/api/models"), api("/api/health")]);
    state.projects = projects; state.registry = registry; state.worker = health.worker;
    const saved = localStorage.getItem("research-genius-project");
    await refresh(projects.find((project) => project.id === saved)?.id || projects[0]?.id);
    render();
    setInterval(async () => {
      if (!state.project || state.busy || dialog.open) return;
      const p = state.project;
      const live = running() || p.state === "planning" || (p.state === "active" && p.config.auto);
      if (!live) return;
      if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
      try { await refresh(); if (!state.busy && !dialog.open) render(); }
      catch (error) { statusMessage(error.message); }
    }, 1100);
  } catch (error) {
    app.innerHTML = `<main class="boot"><h1>ResearchGenius</h1><p class="error">${safe(error.message)}</p>
      <p>Check the local server and reload the page.</p></main>`;
  }
}
boot();

