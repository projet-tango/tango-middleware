"use strict";
// ---------------------------------------------------------------- helpers
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : String(c));
  return el;
}
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body !== undefined ? { "Content-Type": "application/json" } : {}, body: body !== undefined ? JSON.stringify(body) : undefined });
  const txt = await r.text();
  let data; try { data = txt ? JSON.parse(txt) : null; } catch { data = txt; }
  if (!r.ok) {
    let msg = data && data.detail !== undefined ? data.detail : data;
    if (Array.isArray(msg)) msg = msg.map(e => `${e.loc}: ${e.msg}`).join("\n");
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}
const clone = o => JSON.parse(JSON.stringify(o));
const fmt = (v, d = 3) => (v === null || v === undefined || Number.isNaN(v)) ? "–" : (typeof v === "number" ? (Math.abs(v) < 0.5 * 10 ** -d ? 0 : v).toFixed(d) : String(v));
const deg = r => r * 180 / Math.PI;
// non-blocking messages (never alert(): it freezes the page while robots move)
function toast(msg, bad) {
  console[bad ? "error" : "log"](msg);
  const box = document.getElementById("toasts"); if (!box) return;
  const t = h("div", { class: "toast" + (bad ? " bad" : ""), role: bad ? "alert" : "status" }, h("p", {}, msg),
    h("button", { class: "ghost small", onclick: () => t.remove() }, "Dismiss"));
  box.append(t);
  setTimeout(() => t.remove(), bad ? 12000 : 5000);
}

// ---------------------------------------------------------------- state
let schema = null, serverCfg = null, draft = null, dirty = false;
let controllers = { controllers: [], errors: {}, files: [] };
let status = null, procedures = null;
let currentPanel = "";

function markDirty() { dirty = true; $("#savebar").classList.remove("hidden"); }
function clearDirty() { dirty = false; $("#savebar").classList.add("hidden"); }

// ---------------------------------------------------------------- JSON-schema forms
function resolve(s) {
  if (!s) return {};
  if (s.$ref) { const name = s.$ref.split("/").pop(); const { $ref, ...rest } = s; return resolve({ ...schema.$defs[name], ...rest }); }
  if (s.allOf && s.allOf.length === 1) { const { allOf, ...rest } = s; return resolve({ ...allOf[0], ...rest }); }
  return s;
}
function unwrapNullable(s) {
  s = resolve(s);
  if (s.anyOf) {
    const nonNull = s.anyOf.filter(x => x.type !== "null");
    if (nonNull.length === 1) return [{ ...resolve(nonNull[0]), description: s.description, title: s.title }, true];
  }
  return [s, false];
}
const pretty = k => k.replace(/_/g, " ");
function labelFor(key, s) { return h("label", { title: key }, pretty(key), s.description ? h("small", {}, s.description) : null); }

// Fields shown by default; everything else is folded under "Advanced settings".
const BASIC = {
  camera: ["source", "width", "height", "fps", "rotate", "flip"],
  detector: ["family"],
  world: ["tags", "homography_mode"],
  logical: ["width", "height", "origin", "heading_unit"],
  ros: ["bus", "domain_id", "namespace"],
  safety: ["request_timeout", "tag_lost_timeout", "min_distance", "stop_out_of_bounds"],
  goto: ["speed_fraction", "clearance", "timeout"],
  plugins: ["dirs", "auto_reload"],
  web: ["host", "port", "allow_code_edit"],
  robot: ["name", "tag_id", "enabled", "output"],
};

function jsonField(obj, key, nullable) {
  const ta = h("textarea", { class: "json", spellcheck: "false" });
  ta.value = obj[key] === null || obj[key] === undefined ? "" : JSON.stringify(obj[key]);
  ta.addEventListener("input", () => {
    const t = ta.value.trim();
    if (!t && nullable) { obj[key] = null; ta.classList.remove("invalid"); markDirty(); return; }
    try { obj[key] = JSON.parse(t); ta.classList.remove("invalid"); markDirty(); } catch { ta.classList.add("invalid"); }
  });
  return ta;
}

function inputFor(s, obj, key, nullable) {
  const v = obj[key];
  if (s.enum) {
    const sel = h("select", {}, nullable ? h("option", { value: "__null" }, "—") : null,
      s.enum.map(e => h("option", { value: JSON.stringify(e), selected: JSON.stringify(e) === JSON.stringify(v) }, String(e))));
    if (v === null && nullable) sel.value = "__null";
    sel.addEventListener("change", () => { obj[key] = sel.value === "__null" ? null : JSON.parse(sel.value); markDirty(); });
    return sel;
  }
  if (s.type === "boolean") {
    if (nullable) {
      const sel = h("select", {}, h("option", { value: "null" }, "— (driver default)"), h("option", { value: "true" }, "yes"), h("option", { value: "false" }, "no"));
      sel.value = JSON.stringify(v ?? null);
      sel.addEventListener("change", () => { obj[key] = JSON.parse(sel.value); markDirty(); });
      return sel;
    }
    const cb = h("input", { type: "checkbox" }); cb.checked = !!v;
    cb.addEventListener("change", () => { obj[key] = cb.checked; markDirty(); });
    return cb;
  }
  if (s.type === "integer" || s.type === "number") {
    const inp = h("input", { type: "number", step: s.type === "integer" ? "1" : "any" });
    inp.value = v ?? "";
    inp.addEventListener("input", () => {
      if (inp.value === "") { if (nullable) { obj[key] = null; markDirty(); } return; }
      const n = Number(inp.value); if (Number.isNaN(n)) return;
      obj[key] = s.type === "integer" ? Math.round(n) : n; markDirty();
    });
    return inp;
  }
  if (s.type === "string") {
    const inp = h("input", { type: "text", size: 28 }); inp.value = v ?? "";
    inp.addEventListener("input", () => { obj[key] = (inp.value === "" && nullable) ? null : inp.value; markDirty(); });
    return inp;
  }
  return null;
}

function arrayTable(itemSchema, arr) {
  const props = Object.entries(itemSchema.properties);
  const wrap = h("div");
  const render = () => {
    wrap.innerHTML = "";
    const tbl = h("table", { class: "edit" }, h("tr", {}, props.map(([k]) => h("th", {}, k)), h("th")));
    arr.forEach((row, i) => {
      tbl.append(h("tr", {}, props.map(([k, ps]) => {
        const [inner, nullable] = unwrapNullable(ps);
        return h("td", {}, inputFor(inner, row, k, nullable) || jsonField(row, k, nullable));
      }), h("td", {}, h("button", { class: "ghost", onclick: () => { arr.splice(i, 1); markDirty(); render(); } }, "Remove"))));
    });
    wrap.append(tbl, h("button", { class: "ghost", onclick: () => {
      const row = {}; for (const [k, ps] of props) { const [inner] = unwrapNullable(ps); row[k] = ps.default ?? (inner.type === "string" ? "" : inner.type === "boolean" ? false : 0); }
      if ("id" in row && arr.length) row.id = Math.max(...arr.map(r => r.id || 0)) + 1;
      arr.push(row); markDirty(); render();
    } }, "+ add"));
  };
  render();
  return wrap;
}

function buildForm(s, obj, opts = {}) {
  s = resolve(s);
  const outer = h("div");
  const adv = h("div");
  for (const [key, ps0] of Object.entries(s.properties || {})) {
    if (opts.skip && opts.skip.includes(key)) continue;
    const box = opts.basic && !opts.basic.includes(key) ? adv : outer;
    const [ps, nullable] = unwrapNullable(ps0);
    if (ps.type === "object" && ps.properties) {
      if (obj[key] == null) obj[key] = {};
      const det = h("details", { open: opts.openNested ? true : null }, h("summary", {}, pretty(key) + (ps.description ? ` — ${ps.description}` : "")), buildForm(ps, obj[key], {}));
      box.append(det);
      continue;
    }
    if (ps.type === "array" && ps.items && resolve(ps.items).properties) {
      if (!Array.isArray(obj[key])) obj[key] = [];
      box.append(h("fieldset", {}, h("legend", {}, pretty(key)), arrayTable(resolve(ps.items), obj[key])));
      continue;
    }
    let input = inputFor(ps, obj, key, nullable);
    if (!input) input = jsonField(obj, key, nullable);
    box.append(h("div", { class: "field" }, labelFor(key, ps0.description ? ps0 : ps), input));
  }
  if (adv.childElementCount) outer.append(h("details", { class: "advanced" }, h("summary", {}, `Advanced settings (${adv.childElementCount})`), adv));
  return outer;
}

function renderSection(id, section, opts = {}) {
  const el = $(id); el.innerHTML = "";
  el.append(buildForm(schema.properties[section], draft[section], { basic: BASIC[section], ...opts }));
}

// ---------------------------------------------------------------- config loading
async function loadConfig(force) {
  const cfg = await api("GET", "/api/config");
  if (!force && dirty) return;
  if (!force && serverCfg && JSON.stringify(cfg) === JSON.stringify(serverCfg)) return;
  serverCfg = cfg; draft = clone(cfg); clearDirty();
  renderForms();
}
function renderForms() {
  renderSection("#form-camera", "camera", { openNested: false });
  renderSection("#form-detector", "detector");
  renderSection("#form-world", "world");
  renderSection("#form-logical", "logical");
  renderSection("#form-ros", "ros");
  renderSection("#form-safety", "safety");
  renderSection("#form-plugins", "plugins");
  renderSection("#form-web", "web");
  renderSection("#form-goto", "goto");
  renderRobots();
  renderPhoneControls();
  updateTagLinks();
  renderExtraCameras();
  renderCameraSelectors();
  renderFraming();
  renderSafetyQuick();
}
async function applyDraft(save) {
  try {
    await api("PUT", "/api/config" + (save ? "?save=true" : ""), draft);
    serverCfg = clone(draft); clearDirty();
    await loadConfig(true);
  } catch (e) { toast("Configuration rejected:\n" + e.message, true); }
}

// ---------------------------------------------------------------- robots tab
function ctrlDesc(name) { return controllers.controllers.find(c => c.name === name); }

function paramInput(name, spec, params) {
  const v = params[name] ?? spec.default;
  if (spec.choices) {
    const sel = h("select", {}, spec.choices.map(c => h("option", { value: JSON.stringify(c), selected: c === v }, String(c))));
    sel.addEventListener("change", () => { params[name] = JSON.parse(sel.value); markDirty(); });
    return sel;
  }
  if (spec.type === "bool") {
    const cb = h("input", { type: "checkbox" }); cb.checked = !!v;
    cb.addEventListener("change", () => { params[name] = cb.checked; markDirty(); }); return cb;
  }
  if (spec.type === "int" || spec.type === "float") {
    const inp = h("input", { type: "number", step: spec.step ?? (spec.type === "int" ? 1 : "any"), min: spec.min ?? undefined, max: spec.max ?? undefined });
    inp.value = v;
    inp.addEventListener("input", () => { if (inp.value !== "") { params[name] = Number(inp.value); markDirty(); } });
    return inp;
  }
  const inp = h("input", { type: "text" }); inp.value = typeof v === "string" ? v : JSON.stringify(v);
  inp.addEventListener("input", () => { let x = inp.value; try { x = JSON.parse(x); } catch {} params[name] = x; markDirty(); });
  return inp;
}

function renderRobots() {
  const box = $("#robotcards"); box.innerHTML = "";
  const rs = resolve(schema.$defs.RobotConfig);
  draft.robots.forEach((r, idx) => {
    const desc = ctrlDesc(r.controller);
    const ctrlSel = h("select", {}, controllers.controllers.map(c => h("option", { value: c.name, selected: c.name === r.controller }, c.name)));
    if (!desc) ctrlSel.prepend(h("option", { value: r.controller, selected: true }, r.controller + " (not found)"));
    ctrlSel.addEventListener("change", () => { r.controller = ctrlSel.value; r.controller_params = {}; markDirty(); renderRobots(); });
    const params = h("div");
    if (desc) {
      params.append(h("p", { class: "muted small" }, desc.description || ""));
      for (const [pn, spec] of Object.entries(desc.params)) {
        params.append(h("div", { class: "field" }, h("label", {}, pn, spec.description ? h("small", {}, spec.description) : null), paramInput(pn, spec, r.controller_params)));
      }
      params.append(h("button", { class: "ghost small", onclick: () => { r.controller_params = {}; markDirty(); renderRobots(); } }, "Default values"));
    }
    const card = h("article", { class: "robotcard", id: "robot-" + r.name },
      h("div", { class: "head" },
        h("h3", {}, r.name), h("span", { class: "note" }, r.tag_id >= 0 ? `tag ${r.tag_id}` : "no tag yet (Setup, Robots and their tags)"),
        h("span", { class: "rstatus", "data-rstatus": r.name })),
      h("div", { class: "row" },
        h("button", { class: "ghost", onclick: () => { selectRobot(r.name); openPanel(""); } }, "Show on the scene"),
        h("button", { class: "ghost", onclick: () => { calRobot = r.name; openPanel("calibration"); } }, "Calibration"),
        h("button", { class: "danger ghost", onclick: () => { if (confirm(`Delete ${r.name}?`)) { draft.robots.splice(idx, 1); markDirty(); renderRobots(); } } }, "Delete")),
      buildForm(rs, r, { skip: ["controller", "controller_params", "calibration", "home"], openNested: false, basic: BASIC.robot }),
      tagHeightEditor(r), homeEditor(r),
      h("details", { class: "fold" }, h("summary", {}, `Controller: ${r.controller}`),
        h("div", { class: "field" }, h("label", {}, "controller"), ctrlSel), params),
      h("details", { class: "fold" }, h("summary", {}, "Calibration values (editable)"), buildForm(schema.$defs.CalibrationData, r.calibration)));
    box.append(card);
  });
  updateRobotLive();
}

$("#addrobot").addEventListener("click", () => {
  const used = new Set(draft.robots.map(r => r.tag_id)); let t = 10; while (used.has(t)) t++;
  let n = draft.robots.length + 1; while (draft.robots.some(r => r.name === "robot" + n)) n++;
  draft.robots.push({ name: "robot" + n, tag_id: t, enabled: true, controller: "heading_pid", controller_params: {},
    output: { type: "twist", topic: "/{name}/cmd_vel" }, calibration: clone(serverCfg.robots[0]?.calibration ?? defaultCalibration()) });
  markDirty(); renderRobots();
});
// height of the robot's tag above the floor: needed to correct the parallax (oblique cameras)
function tagHeightEditor(r) {
  const i = h("input", { type: "number", step: "0.5", min: "0" });
  i.value = r.calibration && r.calibration.tag_height ? +(r.calibration.tag_height * 100).toFixed(1) : "";
  i.addEventListener("input", () => { r.calibration.tag_height = i.value === "" ? 0 : Number(i.value) / 100; markDirty(); });
  return h("div", { class: "field" },
    h("label", { title: "Seen at an angle a raised tag appears away from its robot; the middleware corrects it with this height. 0 = tag on the floor." }, "Tag height (cm)",
      h("small", {}, "from the floor to the tag, with a ruler")), i);
}

// home position (GAMA units) and go-to, in the robot card
function homeEditor(r) {
  const unit = draft.logical.heading_unit;
  const box = h("div", {}, h("h4", {}, "Home position"), h("p", { class: "note" }, "Where the robot starts a GAMA run, in GAMA coordinates. Easiest: put the robot at its start spot, then Use current position."));
  const mk = (k, v) => { const i = h("input", { type: "number", step: "any", placeholder: k }); i.value = v ?? ""; return i; };
  const hx = mk("x", r.home?.x), hy = mk("y", r.home?.y), hh = mk("heading", r.home?.heading);
  const upd = () => {
    if (hx.value === "" || hy.value === "") { r.home = null; } else r.home = { x: Number(hx.value), y: Number(hy.value), heading: hh.value === "" ? null : Number(hh.value) };
    markDirty();
  };
  [hx, hy, hh].forEach(i => i.addEventListener("input", upd));
  box.append(h("div", { class: "row" }, h("label", { class: "small" }, "x ", hx), h("label", { class: "small" }, "y ", hy), h("label", { class: "small" }, `heading (${unit}) `, hh)),
    h("div", { class: "row" },
      h("button", { class: "ghost", onclick: async () => {
        if (dirty) return toast("Apply the pending changes first.", true);
        try { await api("POST", `/api/robots/${r.name}/home_here`); await loadConfig(true); } catch (e) { toast(e.message, true); }
      } }, "Use current position"),
      h("button", { class: "ghost", onclick: () => { hx.value = hy.value = hh.value = ""; upd(); } }, "Clear")));
  return box;
}
function defaultCalibration() {
  const o = {}; for (const [k, s] of Object.entries(resolve(schema.$defs.CalibrationData).properties)) o[k] = s.default ?? null; return o;
}

function updateRobotLive() {
  if (!status) return;
  for (const el of $$("[data-rstatus]")) {
    const n = el.dataset.rstatus; const c = status.control.robots[n]; const w = status.world.robots[n]; const p = status.presence[n];
    if (!c) { el.textContent = "(not applied)"; continue; }
    el.innerHTML = "";
    el.append(h("span", { class: "dot " + (w && w.visible ? "ok" : "bad") }), w && w.visible ? "visible" : "not visible", " · ", c.status);
    if (p && p.known) el.append(" · ", h("span", { class: p.online ? "ok" : "bad" }, p.online ? "reachable" : "no subscriber"));
  }
}

// ---------------------------------------------------------------- dashboard
function renderStatus() {
  const s = status; if (!s) return;
  renderChecks();
  $("#unsaved").classList.toggle("hidden", !s.config_dirty || dirty);
  $("#cfgpath").textContent = s.config_path ? "File: " + s.config_path : "No configuration file yet (it will be config/config.yaml)";
  updateRobotLive();
}

// ---------------------------------------------------------------- controllers tab
async function loadControllers() {
  controllers = await api("GET", "/api/controllers");
  const list = $("#ctrllist"); list.innerHTML = "";
  for (const c of controllers.controllers) {
    list.append(h("details", {}, h("summary", {}, c.name, " ", h("span", { class: "muted small" }, c.origin === "builtin" ? "built-in" : c.origin)),
      h("p", { class: "small" }, c.description),
      h("table", {}, h("tr", {}, h("th", {}, "parameter"), h("th", {}, "default"), h("th", {}, "bounds"), h("th", {}, "description")),
        Object.entries(c.params).map(([k, p]) => h("tr", {}, h("td", {}, k), h("td", {}, JSON.stringify(p.default)),
          h("td", {}, p.choices ? p.choices.join(" | ") : `${p.min ?? ""} … ${p.max ?? ""}`), h("td", {}, p.description))))));
  }
  const errs = $("#ctrlerrors"); errs.innerHTML = "";
  const e = Object.entries(controllers.errors);
  if (!e.length) errs.textContent = "none";
  for (const [f, tb] of e) errs.append(h("div", {}, h("b", {}, f), h("pre", { class: "err" }, tb)));
  const sel = $("#ctrlfiles"); const prev = sel.value; sel.innerHTML = "";
  for (const f of controllers.files) { const name = f.split(/[\\/]/).pop(); sel.append(h("option", { value: name, selected: name === prev }, name)); }
  for (const b of ["#ctrlopen", "#ctrlnew", "#ctrlsave"]) $(b).disabled = !controllers.allow_code_edit;
  if (draft) renderRobots();
}
let openFile = null;
$("#ctrlopen").addEventListener("click", async () => {
  const f = $("#ctrlfiles").value; if (!f) return;
  try { const r = await api("GET", "/api/controllers/source/" + f); openFile = f; $("#ctrlcode").value = r.code; $("#ctrlmsg").textContent = f; } catch (e) { toast(e.message, true); }
});
$("#ctrlnew").addEventListener("click", async () => {
  const n = $("#ctrlnewname").value.trim(); if (!n) return;
  try { const r = await api("POST", "/api/controllers/new", { name: n }); await loadControllers(); $("#ctrlfiles").value = r.filename; $("#ctrlopen").click(); } catch (e) { toast(e.message, true); }
});
$("#ctrlsave").addEventListener("click", async () => {
  if (!openFile) return toast("No file open", true);
  try {
    const r = await api("PUT", "/api/controllers/source/" + openFile, { code: $("#ctrlcode").value });
    $("#ctrlmsg").innerHTML = ""; $("#ctrlmsg").append(r.errors ? h("span", { class: "bad" }, "saved, but loading failed (see on the left)") : h("span", { class: "ok" }, "saved and reloaded"));
    await loadControllers();
  } catch (e) { $("#ctrlmsg").innerHTML = ""; $("#ctrlmsg").append(h("span", { class: "bad" }, e.message)); }
});
$("#ctrlcode").addEventListener("keydown", ev => {
  if (ev.key === "Tab") { ev.preventDefault(); const t = ev.target, s = t.selectionStart; t.setRangeText("    ", s, t.selectionEnd, "end"); }
  if ((ev.ctrlKey || ev.metaKey) && ev.key === "s") { ev.preventDefault(); $("#ctrlsave").click(); }
});
$("#ctrlreload").addEventListener("click", async () => { await api("POST", "/api/controllers/reload"); await loadControllers(); });

// ---------------------------------------------------------------- network tab
async function loadNetwork() {
  const n = await api("GET", "/api/network");
  const info = n.info || {};
  const env = $("#rosenv"); env.innerHTML = "";
  const kv = (k, v, cls) => env.append(h("div", {}, k), h("div", { class: cls || "" }, v ?? "–"));
  kv("Bus", n.bus, n.bus === "ros2" ? "ok" : "warn");
  if (n.bus_error) kv("Error", n.bus_error, "bad");
  if (!info.available) kv("ROS 2", info.reason || "unavailable (rclpy not found — source the ROS 2 installation)", "warn");
  kv("Node", info.node); kv("RMW", info.rmw); kv("Domain ID", info.domain_id);
  for (const [k, v] of Object.entries(info.env || {})) kv(k, v === null ? "(not set)" : v, v === null ? "muted" : "");

  const pres = $("#presence"); pres.innerHTML = "";
  const tbl = h("table", {}, h("tr", {}, ["Robot", "Command topic", "Subscribers", "Camera"].map(x => h("th", {}, x))));
  for (const r of serverCfg.robots) {
    const p = status?.presence?.[r.name] || {}; const w = status?.world?.robots?.[r.name] || {};
    tbl.append(h("tr", {}, h("td", {}, r.name), h("td", {}, h("code", {}, p.topic || r.output.topic.replace("{name}", r.name))),
      h("td", {}, p.known ? h("span", { class: p.online ? "ok" : "bad" }, h("span", { class: "dot " + (p.online ? "ok" : "bad") }), p.online ? p.subscribers.join(", ") : "no node listening") : h("span", { class: "muted" }, "n/a")),
      h("td", {}, h("span", { class: "dot " + (w.visible ? "ok" : "bad") }), w.visible ? "tag visible" : "tag not visible")));
  }
  pres.append(tbl);

  const topics = info.topics || [];
  const byName = Object.fromEntries(topics.map(t => [t.name, t]));
  const tm = $("#topicmap"); tm.innerHTML = "";
  tm.append(h("tr", {}, ["Topic", "Type", "Dir.", "Role", "Other side"].map(x => h("th", {}, x))));
  for (const r of n.topic_map) {
    const g = byName[r.topic]; let other = h("span", { class: "muted" }, info.available ? "not in the graph" : "n/a");
    if (g) {
      const cnt = r.dir === "pub" ? g.subscribers : g.publishers;
      const label = r.dir === "pub" ? `${g.subscribers} subscriber(s)` : `${g.publishers} publisher(s)`;
      other = h("span", { class: cnt > 0 ? "ok" : "warn" }, label);
    }
    tm.append(h("tr", {}, h("td", {}, h("code", {}, r.topic)), h("td", {}, r.type), h("td", {}, r.dir === "pub" ? "→ publishes" : "← subscribes"), h("td", {}, r.doc), h("td", {}, other)));
  }
  $("#nodecount").textContent = info.nodes ? `(${info.nodes.length})` : "";
  const nl = $("#nodes"); nl.innerHTML = ""; (info.nodes || []).forEach(x => nl.append(h("li", {}, x)));
  const filt = $("#topicfilter").value.toLowerCase();
  const tt = $("#topics"); tt.innerHTML = "";
  tt.append(h("tr", {}, ["Topic", "Type", "Pub", "Sub"].map(x => h("th", {}, x))));
  topics.filter(t => !filt || t.name.toLowerCase().includes(filt)).forEach(t => tt.append(h("tr", {}, h("td", {}, h("code", {}, t.name)), h("td", { class: "small" }, t.types.join(", ")), h("td", {}, t.publishers), h("td", {}, t.subscribers))));
}
$("#topicfilter").addEventListener("input", () => loadNetwork());

// ---------------------------------------------------------------- deployment tab
let lastScan = null;
function identOptions() {
  const o = { motion: $("#identmotion").value };
  if ($("#identraw").value !== "") o.raw = Number($("#identraw").value);
  return o;
}
function prefillWorldDims() {
  if (!draft) return;
  if (!$("#disctpl").value) $("#disctpl").value = draft.robots[0]?.output.topic || "/{name}/cmd_vel";
}
function nextUnassigned() { return Math.min(0, ...draft.robots.map(r => r.tag_id)) - 1; }
function newRobot(name, tag) {
  let n = name, k = 2; while (draft.robots.some(r => r.name === n)) n = `${name}_${k++}`;
  const tpl = draft.robots[0]?.output || { type: "twist", topic: "/{name}/cmd_vel" };
  return { name: n, tag_id: tag, enabled: true, controller: draft.robots[0]?.controller || "heading_pid", controller_params: {},
    output: clone(tpl), calibration: defaultCalibration() };
}
function renderScan() {
  const t = $("#scantable"); t.innerHTML = "";
  if (!lastScan) return;
  $("#scaninfo").textContent = `${lastScan.tags.length} tag(s) over ${lastScan.frames} frame(s)` + (lastScan.homography_valid ? "" : " — homography not valid");
  t.append(h("tr", {}, ["Tag", "Current role", "Seen", "Image (px)", "World (m)", "Action (draft)"].map(x => h("th", {}, x))));
  for (const g of lastScan.tags) {
    const inDraftWorld = draft.world.tags.some(w => w.id === g.id);
    const draftRobot = draft.robots.find(r => r.tag_id === g.id);
    const role = g.role === "world" ? h("span", { class: "ok" }, "world landmark")
      : g.role === "robot" ? h("span", { class: "ok" }, "robot " + g.robot)
      : inDraftWorld ? h("span", { class: "warn" }, "world landmark (draft)")
      : draftRobot ? h("span", { class: "warn" }, `robot ${draftRobot.name} (draft)`)
      : h("span", { class: "warn" }, "unknown");
    let action = "";
    if (g.role === "unknown" && !inDraftWorld && !draftRobot) {
      const sel = h("select", {}, h("option", { value: "" }, "assign to…"),
        draft.robots.map(r => h("option", { value: "r:" + r.name }, "robot " + r.name + (r.tag_id < 0 ? " (unassigned)" : ` (#${r.tag_id})`))),
        h("option", { value: "new" }, "new robot"),
        g.world ? h("option", { value: "world" }, "world landmark (measured position)") : null);
      sel.addEventListener("change", () => {
        const v = sel.value; if (!v) return;
        if (v === "world") draft.world.tags.push({ id: g.id, x: +g.world[0].toFixed(4), y: +g.world[1].toFixed(4) });
        else if (v === "new") draft.robots.push(newRobot("robot_" + g.id, g.id));
        else draft.robots.find(x => x.name === v.slice(2)).tag_id = g.id;
        markDirty(); renderForms(); renderScan();
      });
      action = sel;
    }
    t.append(h("tr", {}, h("td", {}, h("b", {}, "#" + g.id)), h("td", {}, role), h("td", {}, Math.round(g.seen * 100) + " %"),
      h("td", {}, `${Math.round(g.u)}, ${Math.round(g.v)}`), h("td", {}, g.world ? `${fmt(g.world[0])}, ${fmt(g.world[1])}` : "–"), h("td", {}, action)));
  }
}
$("#scanbtn").addEventListener("click", async () => {
  $("#scaninfo").textContent = "scan…";
  try { lastScan = await api("GET", "/api/setup/scan?duration=" + $("#scandur").value); renderScan(); } catch (e) { toast(e.message, true); }
});
$("#proposeworld").addEventListener("click", async () => {
  const out = $("#worldproposal"); out.textContent = "scan…";
  try {
    const r = await api("POST", "/api/setup/propose_world", { width: Number($("#wwidth").value) || null, height: Number($("#wheight").value) || null,
      rotation: Number($("#wrot").value), mirror: $("#wmirror").checked, duration: Number($("#scandur").value) });
    lastScan = r.scan; renderScan();
    out.innerHTML = "";
    if (r.estimated) out.append(h("p", { class: "small" }, h("b", {}, `Estimated from the printed tags (${fmt(r.estimated.tag_size * 1000, 0)} mm): `),
      `${fmt(r.estimated.width, 2)} m × ${fmt(r.estimated.height, 2)} m between tag centres (±2 %, fit ${fmt(r.estimated.rms_px, 2)} px). `,
      "Positions are relative to these 4 tags anyway: the size only sets the units (m/s, tolerances)."));
    const keepBox = h("input", { type: "checkbox" });
    out.append(h("table", {}, h("tr", {}, h("th", {}, "Tag"), h("th", {}, "x (m)"), h("th", {}, "y (m)")),
      r.tags.map(t => h("tr", {}, h("td", {}, "#" + t.id), h("td", {}, t.x), h("td", {}, t.y)))),
      h("label", { class: "small" }, keepBox, " also keep the other existing landmarks"),
      h("div", { class: "row" }, h("button", { class: "primary", onclick: () => {
        const keep = keepBox.checked ? draft.world.tags.filter(t => !r.tags.some(n => n.id === t.id)) : [];
        draft.world.tags = [...r.tags, ...keep];
        draft.robots.forEach(rb => { if (r.tags.some(t => t.id === rb.tag_id)) rb.tag_id = nextUnassigned(); });
        markDirty(); renderForms(); renderScan();
        out.append(h("div", { class: "ok small" }, "Proposal copied to the draft — check it, then click \"Apply\"."));
      } }, "Use (draft)")));
  } catch (e) { out.innerHTML = ""; out.append(h("div", { class: "bad" }, e.message)); }
});
$("#measureextra").addEventListener("click", async () => {
  try {
    const r = await api("POST", "/api/setup/measure_tags", { duration: Number($("#scandur").value) });
    lastScan = r.scan; renderScan();
    const cand = r.tags.filter(t => !draft.world.tags.some(w => w.id === t.id) && !draft.robots.some(rb => rb.tag_id === t.id));
    const info = $("#measureinfo"); info.innerHTML = "";
    if (!cand.length) { info.textContent = "no unknown tag to add"; return; }
    // unchecked by default: an unknown tag may be on a robot that is not configured yet
    const boxes = cand.map(t => [h("input", { type: "checkbox" }), t]);
    info.append(h("div", { class: "warn" }, "Only tick the tags fixed to the floor (not the robots' ones):"),
      h("table", {}, boxes.map(([cb, t]) => h("tr", {}, h("td", {}, cb), h("td", {}, "#" + t.id), h("td", {}, `x ${t.x}`), h("td", {}, `y ${t.y}`)))),
      h("button", { class: "ghost", onclick: () => {
        const add = boxes.filter(([cb]) => cb.checked).map(([, t]) => t);
        draft.world.tags.push(...add);
        if (add.length) { markDirty(); renderForms(); renderScan(); }
        info.textContent = add.length ? `${add.length} landmark(s) added to the draft: ${add.map(t => "#" + t.id).join(", ")}` : "nothing added";
      } }, "Add the selection (draft)"));
  } catch (e) { toast(e.message, true); }
});
$("#robotsfromtags").addEventListener("click", () => {
  if (!lastScan) return toast("Run a scan first", true);
  const unk = lastScan.tags.filter(t => t.role === "unknown" && !draft.robots.some(r => r.tag_id === t.id) && !draft.world.tags.some(w => w.id === t.id));
  unk.forEach(t => draft.robots.push(newRobot("robot_" + t.id, t.id)));
  if (unk.length) { markDirty(); renderForms(); renderScan(); }
  toast(unk.length ? `${unk.length} robot(s) added to the draft (check their topics in the Robots panel).` : "No unknown tag.");
});
$("#discover").addEventListener("click", async () => {
  const out = $("#discoverout"); out.textContent = "searching…";
  const tpl = $("#disctpl").value || "/{name}/cmd_vel";
  try {
    const r = await api("GET", "/api/setup/discover_robots?template=" + encodeURIComponent(tpl));
    out.innerHTML = "";
    if (!r.available) { out.append(h("div", { class: "warn small" }, r.reason)); return; }
    if (!r.robots.length) { out.append(h("div", { class: "muted small" }, `no topic matches ${r.template}`)); return; }
    const boxes = [];
    out.append(h("table", {}, h("tr", {}, ["", "Robot", "Topic", "Type", "Subscribers"].map(x => h("th", {}, x))),
      r.robots.map(x => {
        const known = x.configured || draft.robots.some(d => d.name === x.name);
        const cb = h("input", { type: "checkbox" }); cb.checked = !known; cb.disabled = known; boxes.push([cb, x]);
        return h("tr", {}, h("td", {}, cb), h("td", {}, x.name, known ? h("span", { class: "muted small" }, " (already configured)") : ""),
          h("td", {}, h("code", {}, x.topic)), h("td", { class: "small" }, x.types.join(", ")),
          h("td", { class: x.subscribers ? "ok" : "warn" }, x.subscribers));
      })),
      h("button", { class: "ghost", onclick: () => {
        let n = 0;
        for (const [cb, x] of boxes) if (cb.checked && !draft.robots.some(d => d.name === x.name)) {
          const rb = newRobot(x.name, nextUnassigned()); rb.output.topic = tpl;
          rb.output.type = x.types.some(t => t.endsWith("Float64MultiArray")) ? "wheels" : x.types.some(t => t.endsWith("/String")) ? "json" : "twist";
          draft.robots.push(rb); n++;
        }
        if (n) { markDirty(); renderForms(); }
        toast(`${n} robot(s) added to the draft. Click "Apply", then "Identify" to assign their tags.`);
      } }, "Add the selection (draft)"));
  } catch (e) { out.textContent = e.message; }
});
function renderIdentTable() {
  const t = $("#identtable"); if (!serverCfg) return;
  if (t.contains(document.activeElement)) return; // don't disturb manual typing
  t.innerHTML = "";
  t.append(h("tr", {}, ["Robot", "Tag", "Seen", "", "Manual entry", "Last identification"].map(x => h("th", {}, x))));
  for (const r of serverCfg.robots) {
    const c = status?.control?.robots?.[r.name]; const w = status?.world?.robots?.[r.name];
    const j = c?.calibration_job; const isIdent = j && j.procedure === "identify";
    const inp = h("input", { type: "number", style: "width:70px" }); inp.value = r.tag_id >= 0 ? r.tag_id : "";
    let last = "";
    if (isIdent) last = h("span", { class: j.status === "done" ? "ok" : j.status === "running" ? "warn" : "bad" },
      j.status === "running" ? `running (${j.phase})` : j.status === "done" ? `found tag #${j.result.tag_id}` : (j.error || j.status));
    t.append(h("tr", {},
      h("td", {}, h("b", {}, r.name)),
      h("td", {}, r.tag_id >= 0 ? "#" + r.tag_id : h("span", { class: "warn" }, "unassigned")),
      h("td", {}, h("span", { class: "dot " + (w?.visible ? "ok" : "bad") })),
      h("td", {}, h("button", { class: "ghost", onclick: () => startIdentify(r.name).catch(e => toast(e.message, true)) }, "Identify")),
      h("td", {}, inp, " ", h("button", { class: "ghost", onclick: async () => {
        if (inp.value === "") return;
        try { await api("POST", `/api/robots/${r.name}/assign_tag`, { tag_id: Number(inp.value) }); await loadConfig(true); } catch (e) { toast(e.message, true); }
      } }, "OK")),
      h("td", { class: "small" }, last)));
  }
}
async function startIdentify(name) {
  if (dirty) throw new Error("Apply the pending changes first.");
  await api("POST", `/api/robots/${name}/identify`, { options: identOptions() });
  waitJob(name).then(() => loadConfig(false)).catch(() => {});
}
async function waitJob(name) {
  for (;;) {
    await new Promise(r => setTimeout(r, 300));
    const s = await api("GET", "/api/status"); const j = s.control.robots[name]?.calibration_job;
    if (j && j.procedure === "identify" && j.status !== "running") return j;
  }
}
$("#identifyall").addEventListener("click", async () => {
  if (dirty) return toast("Apply the pending changes first.", true);
  const todo = serverCfg.robots.filter(r => r.tag_id < 0 || !(status?.world?.robots?.[r.name]?.visible));
  if (!todo.length) return toast("All robots have a visible tag.");
  const btn = $("#identifyall"); btn.disabled = true;
  const report = [];
  try {
    for (const r of todo) {
      try { await startIdentify(r.name); const j = await waitJob(r.name); report.push(`${r.name} : ${j.status === "done" ? "#" + j.result.tag_id : j.error}`); }
      catch (e) { report.push(`${r.name} : ${e.message}`); }
    }
  } finally { btn.disabled = false; await loadConfig(true); }
  toast("Identification finished:\n" + report.join("\n"));
});

// ---------------------------------------------------------------- misc
$("#probe").addEventListener("click", async () => {
  $("#probeout").textContent = "searching…";
  const cams = await api("GET", "/api/cameras");
  $("#probeout").textContent = cams.length ? cams.map(c => `#${c.index} (${c.width}×${c.height})`).join(", ") + " — set 'source' to the index" : "no local camera found";
});
$("#relock").addEventListener("click", () => api("POST", "/api/world/relock"));

// ---------------------------------------------------------------- several cameras
let previewCamera = "";
function cameraNames() {
  if (!serverCfg) return [];
  return [serverCfg.camera.name, ...serverCfg.cameras.filter(c => c.enabled).map(c => c.name)];
}
function renderCameraSelectors() {
  const names = cameraNames();
  if (previewCamera && !names.includes(previewCamera)) previewCamera = "";
  for (const sel of $$(".camsel")) {
    sel.innerHTML = "";
    names.forEach((n, i) => sel.append(h("option", { value: i === 0 ? "" : n, selected: (i === 0 ? "" : n) === previewCamera }, n)));
    sel.style.display = names.length > 1 ? "" : "none";
    sel.onchange = () => { previewCamera = sel.value; renderCameraSelectors(); updateVideo(); renderFraming(); };
  }
}
let camKey = "";
function renderCameraTable() {
  const t = $("#camtable"); if (!t || !status || !status.cameras) return;
  const key = JSON.stringify(status.cameras.map(c => [c.name, c.error, Math.round(c.fps), c.homography_valid, c.robots_visible,
    c.camera && [c.camera.x.toFixed(2), c.camera.y.toFixed(2), c.camera.height.toFixed(2)]]));
  if (key === camKey) return;
  camKey = key;
  t.innerHTML = "";
  // one block per camera, label and value: fits the panel width without scrolling sideways
  for (const c of status.cameras) {
    const extra = c.name !== serverCfg.camera.name;
    const kv = (k, v, cls) => h("tr", {}, h("td", {}, k), h("td", { class: cls || "" }, v));
    t.append(h("tbody", {},
      h("tr", { class: "camhead" }, h("th", {}, h("b", {}, c.name), ` · ${c.source}`),
        h("th", {}, h("button", { class: "ghost small", onclick: () => { previewCamera = extra ? c.name : ""; renderCameraSelectors(); updateVideo(); } }, "Show"))),
      kv("State", c.error || `${fmt(c.fps, 0)} fps`, c.error ? "bad" : "ok"),
      kv("Boundary tags", c.homography_valid ? `${c.world_tags_visible.join(", ")} (error ${fmt(c.reprojection_error * 1000, 1)} mm)` : "fewer than 4 visible", c.homography_valid ? "ok" : "bad"),
      kv("Position (estimated)", c.camera ? `(${fmt(c.camera.x, 2)}, ${fmt(c.camera.y, 2)}) m, ${fmt(c.camera.height, 2)} m high, tilted ${fmt(c.camera.tilt_deg, 0)}°` : "–"),
      kv("Robots seen", c.robots_visible.join(", ") || "none")));
  }
}
function renderExtraCameras() {
  const box = $("#form-cameras"); if (!box || !draft) return;
  box.innerHTML = "";
  const cs = resolve(schema.$defs.CameraConfig);
  draft.cameras.forEach((cam, i) => {
    box.append(h("details", { open: !cam.__seen ? true : null }, h("summary", {}, `${cam.name} — ${cam.source}${cam.enabled ? "" : " (disabled)"}`),
      buildForm(cs, cam, { basic: ["name", "enabled", ...BASIC.camera] }),
      h("div", { class: "row" }, h("button", { class: "danger ghost", onclick: () => {
        if (confirm(`Remove camera ${cam.name}?`)) { draft.cameras.splice(i, 1); markDirty(); renderExtraCameras(); }
      } }, "Remove this camera"))));
  });
}
$("#addcam").addEventListener("click", () => {
  const used = new Set([draft.camera.name, ...draft.cameras.map(c => c.name)]);
  let n = 2; while (used.has("cam" + n)) n++;
  const cam = clone(serverCfg.camera); cam.name = "cam" + n; cam.source = $("#newcamsrc").value; cam.enabled = true;
  if (cam.mobile) cam.mobile.pairing_code = "";
  draft.cameras.push(cam); markDirty(); renderExtraCameras();
});

// ---------------------------------------------------------------- start guide
let stepsKey = "";
function renderSteps() {
  const s = status; if (!s || !serverCfg) return;
  const hl = s.health, w = s.world, cfg = serverCfg;
  const robots = cfg.robots.filter(r => r.enabled);
  const missing = w.world_tags_expected.filter(i => !w.world_tags_visible.includes(i));
  const seen = robots.filter(r => w.robots[r.name] && w.robots[r.name].visible);
  const known = robots.filter(r => s.presence[r.name] && s.presence[r.name].known);
  const online = known.filter(r => s.presence[r.name].online);
  const calibrated = robots.filter(r => r.calibration && r.calibration.calibrated_at);
  const homed = robots.filter(r => r.home);
  const q = s.checks ? s.checks.overall : "unknown";
  const gamaOn = s.gama.last_request_age !== null && s.gama.last_request_age < 2;
  const st = (ok, warn) => ok ? "ok" : warn ? "warn" : "bad";
  const steps = [
    ["Camera streaming", "camera", st(hl.camera_ok, (s.cameras || []).some(c => !c.error)),
      hl.camera_ok ? ((s.cameras || []).length > 1 ? `${s.cameras.length} cameras, ` + s.cameras.map(c => `${c.name} ${fmt(c.fps, 0)} fps`).join(", ") : `${fmt(hl.fps, 0)} fps from ${cfg.camera.source}`) : (hl.camera_error || "no image"),
      "Pick the camera source. For a phone: set source to 'mobile', open the Tango Camera app and type the pairing code."],
    ["Boundary tags in view", "corners", st(w.valid && !missing.length, w.valid), w.valid ? (missing.length ? `missing: ${missing.join(", ")}` : `all ${w.world_tags_expected.length} visible, error ${fmt(w.reprojection_error * 1000, 1)} mm`) : "homography not computed",
      "Print the boundary tags (Setup, Print tags), lay them flat at the corners, then Setup, Field corners: Propose the corners."],
    ["Image quality", "camera", q === "unknown" ? "warn" : q, s.checks && s.checks.checks.filter(c => c.status === q && q !== "ok").map(c => c.label).join(", ") || (q === "ok" ? "lighting and tags look good" : "waiting for frames"),
      "Fix the red lines of the setup checks: light, glare, tag size, focus."],
    ["Robots seen by the camera", "assign", st(robots.length && seen.length === robots.length, seen.length), `${seen.length}/${robots.length} visible`,
      "Stick a tag on each robot (FRONT arrow forward). Setup, Robots and their tags: Identify finds which tag is on which robot."],
    ["Robots listening on ROS", "network", s.bus.kind !== "ros2" ? "warn" : st(known.length && online.length === known.length, online.length), s.bus.kind !== "ros2" ? "no ROS 2 (loopback bus)" : `${online.length}/${known.length} with a subscriber on their command topic`,
      "Start the robots' ROS nodes; same ROS_DOMAIN_ID as the middleware."],
    (() => { const rank = { ok: 0, unknown: 1, warn: 2, bad: 3 };
      const p = s.checks && s.checks.checks.filter(c => c.id === "parallax" || c.id.endsWith(".parallax")).sort((a, b) => rank[b.status] - rank[a.status])[0];
      const st2 = !p || p.status === "unknown" ? "warn" : p.status;
      return ["Robot tag heights (parallax)", "robots", st2, p ? p.value : "waiting for the camera position",
        "Robots: measure each robot's tag height above the floor. Matters most with a camera at head height."]; })(),
    ["Robots calibrated", "calibration", st(robots.length && calibrated.length === robots.length, calibrated.length), `${calibrated.length}/${robots.length}`,
      "Calibration: pick a robot, then Calibrate, one robot at a time, with room around it."],
    ["Home positions set", "scene", st(robots.length && homed.length === robots.length, homed.length), `${homed.length}/${robots.length} (optional)`,
      "Select a robot on the scene, put it at its start spot, then Set home here."],
    ["GAMA connected", "scene", st(gamaOn, s.gama.publishers_on_requests > 0), gamaOn ? "requests arriving" : (s.gama.publishers_on_requests ? "publisher present, no request yet" : "no request yet"),
      "Run the GAMA model (docs/gama/tango_demo.gaml): it publishes on /tango/requests."],
  ];
  const key = JSON.stringify(steps.map(x => [x[2], x[3]]));
  if (key === stepsKey) return;
  stepsKey = key;
  const ol = $("#steps"); ol.innerHTML = "";
  for (const [title, tab, state, detail, how] of steps) {
    ol.append(h("li", { class: "step " + state, tabindex: "0", role: "button", onclick: () => goStep(tab), onkeydown: e => { if (e.key === "Enter") goStep(tab); } },
      h("span", { class: "dot " + state, "aria-label": state === "ok" ? "done" : state === "warn" ? "to check" : "to do" }), h("b", {}, title), h("span", { class: "detail" }, detail),
      state !== "ok" ? h("div", { class: "how" }, how) : null));
  }
}
$("#placeall").addEventListener("click", async () => {
  try { const r = await api("POST", "/api/place", {}); $("#placeinfo").textContent = "placing " + r.placing.join(", "); }
  catch (e) { toast(e.message, true); }
});
$("#cancelplace").addEventListener("click", async () => {
  for (const r of serverCfg.robots) await api("DELETE", `/api/robots/${r.name}/goto`).catch(() => {});
  $("#placeinfo").textContent = "cancelled";
});

// ---------------------------------------------------------------- phone quick controls
function renderPhoneControls() {
  const box = $("#phonecontrols"); if (!box || !serverCfg) return;
  box.innerHTML = "";
  const cam = serverCfg.camera, m = cam.mobile;
  if ((cam.source || "").trim().toLowerCase() !== "mobile") return;
  const sel = (label, value, options, onchange, tip) => {
    const s = h("select", {}, options.map(([v, t]) => h("option", { value: JSON.stringify(v), selected: JSON.stringify(v) === JSON.stringify(value) }, t)));
    s.addEventListener("change", () => onchange(JSON.parse(s.value)));
    return h("label", { class: "small", title: tip || "" }, label, " ", s);
  };
  const set = async mut => {
    const c = clone(serverCfg.camera); mut(c);
    try { await api("PATCH", "/api/config/camera?save=true", c); serverCfg.camera = c; draft.camera = clone(c); renderSection("#form-camera", "camera"); renderPhoneControls(); }
    catch (e) { toast(e.message, true); }
  };
  box.append(h("div", { class: "row quick" },
    sel("Resolution", [cam.width, cam.height], [[[640, 480], "640×480 (4:3)"], [[1280, 720], "1280×720 (16:9)"], [[1280, 960], "1280×960 (4:3)"], [[1920, 1080], "1920×1080 (16:9)"], [[1920, 1440], "1920×1440 (4:3)"]],
      v => set(c => { c.width = v[0]; c.height = v[1]; }), "Higher = smaller tags still readable, but more Wi-Fi and CPU. 4:3 suits a square field"),
    sel("FPS", cam.fps, [[15, "15"], [30, "30"], [60, "60"]], v => set(c => { c.fps = v; })),
    sel("Max exposure", m.max_exposure_ms, [[null, "auto"], [20, "20 ms"], [10, "10 ms"], [5, "5 ms"]],
      v => set(c => { c.mobile.max_exposure_ms = v; }), "Shorter = less motion blur, needs more light. 10 / 20 ms avoid flicker under 50 Hz lights"),
    sel("Focus", m.focus, [["auto", "auto"], ["infinity", "fixed (far)"]], v => set(c => { c.mobile.focus = v; })),
    sel("Lens", m.lens, [["back", "back"], ["front", "front"]], v => set(c => { c.mobile.lens = v; })),
    sel("Torch", m.torch, [[false, "off"], [true, "on"]], v => set(c => { c.mobile.torch = v; })),
    sel("JPEG", m.jpeg_quality, [[60, "60"], [80, "80"], [90, "90"]], v => set(c => { c.mobile.jpeg_quality = v; }), "Image compression: lower = less Wi-Fi bandwidth")));
}

// ---------------------------------------------------------------- framing: phone zoom and crop
// Acts on the camera shown in the panel. Zoom makes the tags bigger in the image (phones only);
// the crop keeps only the field: faster detection, a larger field in the video.
async function patchCamera(name, mut) {
  const cfg = clone(serverCfg), main = cfg.camera.name === name;
  const c = main ? cfg.camera : cfg.cameras.find(x => x.name === name);
  mut(c);
  await api("PATCH", main ? "/api/config/camera?save=true" : "/api/config/cameras?save=true", main ? c : cfg.cameras);
  cameraChanged(cfg);
}
// keep unapplied edits elsewhere in the forms: only the camera sections are refreshed
function cameraChanged(cfg) {
  serverCfg.camera = cfg.camera; serverCfg.cameras = cfg.cameras;
  draft.camera = clone(cfg.camera); draft.cameras = clone(cfg.cameras);
  renderSection("#form-camera", "camera", { openNested: false });
  renderExtraCameras(); renderPhoneControls(); renderFraming();
}
async function setCrop(name, body) {
  const r = await api("POST", `/api/cameras/${encodeURIComponent(name)}/crop`, body);
  const cfg = clone(serverCfg), c = [cfg.camera, ...cfg.cameras].find(x => x.name === name);
  c.crop = r.crop; cameraChanged(cfg);
  return r;
}
function renderFraming() {
  const box = $("#framing"); if (!box || !serverCfg) return;
  const name = previewCamera || serverCfg.camera.name;
  const cam = name === serverCfg.camera.name ? serverCfg.camera : serverCfg.cameras.find(c => c.name === name);
  if (!cam) { box.innerHTML = ""; return; }
  box.innerHTML = "";
  const isPhone = (cam.source || "").trim().toLowerCase() === "mobile";
  const run = async fn => { try { await fn(); } catch (e) { toast(e.message, true); } };
  const crop = cam.crop;
  const pct = v => Math.round(v * 100);
  box.append(h("p", { class: "lead" }, crop
    ? `Cropped to ${pct(crop[2] - crop[0])} % × ${pct(crop[3] - crop[1])} % of the image. Tags outside the crop are not seen.`
    : "The whole image is used."));
  const row = h("div", { class: "row quick" });
  if (isPhone) {
    const zoom = cam.mobile.zoom || 1;
    const s = h("select", { "aria-label": "Phone zoom" }, [1, 1.5, 2, 3, 4].concat([1, 1.5, 2, 3, 4].includes(zoom) ? [] : [zoom])
      .map(z => h("option", { value: z, selected: z === zoom }, `${z}×`)));
    // a new zoom moves everything in the image: the old crop no longer frames the field
    s.addEventListener("change", () => run(() => patchCamera(name, c => { c.mobile.zoom = +s.value; c.crop = null; })));
    row.append(h("label", { class: "small", title: "Zoom in until the field fills the image: tags get more pixels and are read from further away" }, "Zoom ", s));
  }
  row.append(
    h("button", { class: "ghost", title: "Keep the field and a small margin around it", onclick: () => run(async () => {
      const r = await setCrop(name, { mode: "field" });
      toast(`Cropped to the field (${pct(r.crop[2] - r.crop[0])} % × ${pct(r.crop[3] - r.crop[1])} % of the image).`);
    }) }, "Crop to the field"),
    crop ? h("button", { class: "ghost", onclick: () => run(async () => {
      await setCrop(name, { mode: "none" });
    }) }, "Use the whole image") : "");
  box.append(row);
  box.append(h("p", { class: "note" }, isPhone
    ? "Zoom first, so the field fills most of the image, then crop. Changing the zoom removes the crop; crop again after moving the camera."
    : "Crop again after moving the camera."));
}

// ---------------------------------------------------------------- safety stops (Robots panel)
function renderSafetyQuick() {
  const box = $("#safetyquick"); if (!box || !serverCfg) return;
  const sf = serverCfg.safety;
  box.innerHTML = "";
  const field = (key, label, help, step, unit = "s") => {
    const inp = h("input", { type: "number", min: 0, step, value: sf[key], "aria-label": label, style: "width: 6em" });
    inp.addEventListener("change", async () => {
      const v = parseFloat(inp.value);
      if (!(v >= 0)) { inp.value = sf[key]; return; }
      const next = { ...serverCfg.safety, [key]: v };
      try {
        await api("PATCH", "/api/config/safety?save=true", next);
        serverCfg.safety = next; draft.safety = clone(next);
        renderSection("#form-safety", "safety"); renderSafetyQuick(); toast(`${label} ${v} ${unit}.`);
      }
      catch (e) { toast(e.message, true); inp.value = sf[key]; }
    });
    return h("div", { class: "field" }, h("label", {}, label, h("small", {}, help)), h("span", {}, inp, " " + unit));
  };
  box.append(
    field("request_timeout", "Stop when GAMA is silent for", "No command from GAMA for this long: the robot's motors stop. 0 = never (the robot keeps its last command).", 0.1),
    field("tag_lost_timeout", "Stop when the tag is lost for", "The camera has not seen the robot's tag for this long: it stops until seen again.", 0.1),
    field("min_distance", "Keep robots apart by", "Centre to centre. A robot never drives towards another one closer than this; it can still turn or back away. 0 = off.", 0.01, "m"),
    h("p", { class: "note" }, "Applied and saved at once. The robot itself also stops on its own when the middleware sends nothing (its own 'watchdog', set on the robot)."));
}

// ---------------------------------------------------------------- printable tags
function parseIds(t) {
  const out = [];
  for (const part of (t || "").split(/[,; ]+/)) {
    const m = part.match(/^(\d+)(?:-(\d+))?$/); if (!m) continue;
    const a = +m[1], b = m[2] ? +m[2] : a; for (let i = a; i <= Math.min(b, a + 200); i++) out.push(i);
  }
  return out;
}
function updateTagLinks() {
  if (!serverCfg) return;
  const ws = $("#tagsize").value || 100, rs = $("#rtagsize").value || 60;
  const q = `size_mm=${ws}&robot_size_mm=${rs}`;
  $("#printworld").href = `/print/tags?which=world&${q}`;
  $("#printrobots").href = `/print/tags?which=robots&size_mm=${rs}`;
  $("#printall").href = `/print/tags?which=all&${q}`;
  $("#ziptags").href = `/api/tags/archive.zip?which=all&${q}`;
  $("#printcustom").href = `/print/tags?which=custom&ids=${parseIds($("#tagids").value).join(",")}&size_mm=${ws}`;
  const g = $("#taggallery"); g.innerHTML = "";
  const add = (id, cap, front, mm) => g.append(h("figure", {},
    h("img", { src: `/api/tags/${id}.svg?size_mm=${mm}${front ? "&front=true" : ""}`, alt: "tag " + id }),
    h("figcaption", {}, cap, h("br"), h("a", { href: `/api/tags/${id}.svg?size_mm=${mm}${front ? "&front=true" : ""}`, download: `tag_${id}.svg` }, "SVG"), " · ",
      h("a", { href: `/api/tags/${id}.png?size=800`, download: `tag_${id}.png` }, "PNG"))));
  for (const t of serverCfg.world.tags) add(t.id, `#${t.id} boundary (${t.x}, ${t.y}) m`, false, ws);
  for (const r of serverCfg.robots) if (r.tag_id >= 0) add(r.tag_id, `#${r.tag_id} ${r.name}`, true, rs);
}
["#tagsize", "#rtagsize", "#tagids"].forEach(id => $(id).addEventListener("input", updateTagLinks));

// ---------------------------------------------------------------- setup checks
let checksKey = "";
function renderChecks() {
  const r = status && status.checks; if (!r) return;
  const key = JSON.stringify(r.checks.map(c => [c.status, c.value]));
  if (key === checksKey) return;
  checksKey = key;
  for (const t of $$("[data-checks]")) {
    t.innerHTML = "";
    if (!r.checks.length) { t.append(h("tr", {}, h("td", { class: "muted" }, "waiting for frames…"))); continue; }
    for (const c of r.checks) {
      t.append(h("tr", {},
        h("td", {}, h("span", { class: "dot " + (c.status === "unknown" ? "" : c.status) }), c.label),
        h("td", { class: c.status === "ok" ? "" : c.status }, c.value),
        h("td", { class: "muted small" }, c.advice || "")));
    }
  }
}

// ---------------------------------------------------------------- phone camera
let mobileKey = "";
function renderMobile() {
  const box = $("#mobilebox"); if (!box || !status) return;
  const m = status.mobile;
  const src = (status.cameras || []).some(c => (c.source || "").trim().toLowerCase() === "mobile") ? "mobile" : (status.camera.source || "").trim().toLowerCase();
  const key = JSON.stringify([src, m && [m.running, m.error, m.https_error, m.pairing_code, m.require_code, m.web, m.app,
    m.client && [m.client.name, m.client.address, Math.round(m.client.fps), m.client.width, JSON.stringify(m.client.stats)],
    (m.cameras || []).map(c => [c.camera, c.device, c.client && [c.client.name, Math.round(c.client.fps)]])]]);
  if (key === mobileKey) return;
  mobileKey = key; box.innerHTML = "";
  if (src !== "mobile") {
    box.append(h("p", { class: "muted small" }, "An Android phone (Tango Camera app) or an iPhone (web page) can be the camera. ",
      "It is found automatically on the local network and reconnects on its own."),
      h("button", { onclick: async () => {
        if (dirty && !confirm("Unapplied changes will be saved too. Continue?")) return;
        draft.camera.source = "mobile"; await applyDraft(true);
      } }, "Use a phone as camera"));
    return;
  }
  if (!m) { box.append(h("p", { class: "bad" }, "Phone receiver stopped: " + (status.camera.error || "starting…"))); return; }
  if (m.error) box.append(h("p", { class: "bad" }, m.error));
  const c = m.client;
  const st = c ? c.stats || {} : {};
  box.append(h("div", { class: "kv" },
    h("span", {}, "State"), c ? h("span", { class: c.frame_age !== null && c.frame_age < 2 ? "ok" : "warn" },
      `${c.name} (${c.platform}) — ${fmt(c.fps, 1)} fps, ${c.width}×${c.height}`) : h("span", { class: "warn" }, "waiting for a phone…"),
    c && st.battery !== undefined ? [h("span", {}, "Phone"), h("span", { class: st.battery < 20 && !st.charging ? "bad" : "" },
      `battery ${st.battery} %${st.charging ? " (charging)" : ""}${st.temperature !== undefined ? `, ${fmt(st.temperature, 0)} °C` : ""}`
      + (st.camera_fps !== undefined ? ` — sensor ${fmt(st.camera_fps, 0)} fps, JPEG ${fmt(st.encode_ms, 1)} ms, ${fmt(st.kbps / 1000, 1)} Mbit/s` : "")
      + (st.exposure_ms ? `, exposure ${fmt(st.exposure_ms, 1)} ms ISO ${st.iso}` : "")
      + (st.screen_on === false ? ", screen off" : ""))] : null,
    h("span", {}, "Pairing code"), h("span", {}, m.require_code ? h("b", { style: "font-size:20px;letter-spacing:.15em" }, m.pairing_code) : "disabled (camera.mobile.require_code)"),
    h("span", {}, "Android app"), h("span", {}, m.app.length ? m.app.join(", ") : "–", h("small", { class: "muted" }, " (found automatically)")),
    h("span", {}, "Web page (iPhone)"), h("span", {}, m.web.length ? h("a", { href: m.web[0], target: "_blank" }, m.web[0].replace(/#.*/, "")) : "–"),
  ));
  if (m.https_error) box.append(h("p", { class: "warn small" }, m.https_error));
  if ((m.cameras || []).length > 1) {
    box.append(h("h4", {}, "Phones per camera"), h("p", { class: "note" }, "Each camera set to 'mobile' gets one phone. A phone gets back the camera it fed last time; a new phone takes a free camera. 'Forget' frees a camera for another phone (e.g. to swap two phones)."),
      h("table", {}, h("tr", {}, h("th", {}, "Camera"), h("th", {}, "Phone"), h("th", {})),
        m.cameras.map(c => h("tr", {}, h("td", {}, h("b", {}, c.camera)),
          h("td", { class: c.client ? "ok" : "warn" }, c.client ? `${c.client.name} — ${fmt(c.client.fps, 1)} fps` : (c.device ? "its phone is offline" : "waiting for a phone")),
          h("td", {}, c.client ? h("button", { class: "ghost", onclick: () => api("POST", "/api/mobile/disconnect?camera=" + encodeURIComponent(c.camera)) }, "Disconnect") : null,
            c.device ? h("button", { class: "ghost", onclick: () => api("POST", "/api/mobile/forget?camera=" + encodeURIComponent(c.camera)) }, "Forget phone") : null)))));
  }
  if (m.web.length) {
    box.append(h("div", { class: "row" },
      h("img", { src: "/api/mobile/qr.png?data=" + encodeURIComponent(m.web[0]), alt: "QR code", style: "width:180px;height:180px;background:#fff;border-radius:6px" }),
      h("p", { class: "muted small", style: "flex:1;min-width:200px" },
        "Scan this QR code: with the iPhone Camera app it opens the camera page (accept the self-signed certificate); ",
        "with the Android app (\"Scan QR code\") it pairs directly. ",
        m.web.length > 1 ? `Other addresses: ${m.web.slice(1).map(u => u.replace(/#.*/, "")).join(", ")}` : "")));
  }
  box.append(h("div", { class: "row" },
    h("button", { class: "ghost", onclick: async () => { if (confirm("Phones already paired will have to pair again. Continue?")) { await api("POST", "/api/mobile/new_code"); await loadConfig(true); } } }, "New code"),
    c ? h("button", { class: "ghost", onclick: () => api("POST", "/api/mobile/disconnect") }, "Disconnect the phone") : null));
  box.append(h("p", { class: "muted small" }, "The quick settings above are applied to the phone at once; the rest is under Main camera settings → Advanced settings → mobile, below. ",
    "Windows: allow Python through the firewall (private network) for ports ", `${m.port}${m.https_port ? " and " + m.https_port : ""} (TCP + UDP).`));
}
$("#apply").addEventListener("click", () => applyDraft(false));
$("#applysave").addEventListener("click", () => applyDraft(true));
$("#revert").addEventListener("click", async () => {
  await loadConfig(true);
  if (typeof renderScan === "function") { renderScan(); $("#measureinfo").textContent = ""; $("#worldproposal").innerHTML = ""; }
});
$("#savecfg").addEventListener("click", async () => { await api("POST", "/api/config/save"); });

let lastLog = 0;
async function pollLogs() {
  try {
    const recs = await api("GET", "/api/logs?after=" + lastLog);
    const box = $("#logs"); const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 5;
    for (const r of recs) {
      lastLog = r.id;
      box.append(h("div", { class: r.level }, `${new Date(r.t * 1000).toLocaleTimeString("en-GB")} ${r.level.padEnd(7)} ${r.name}: ${r.msg}`));
    }
    while (box.childElementCount > 500) box.firstChild.remove();
    if (atBottom) box.scrollTop = box.scrollHeight;
  } catch {}
}


// ================================================================ the shell: scene at the centre, everything opens from it
let selected = null, calRobot = null, mode = "run", picking = false, videoBig = false;
const layers = { plan: true, video: true, trails: false, grid: true };
const trails = {};          // robot -> [[x, y, t]] (metres), last 20 s
let hist = null;            // tracking history of the selected robot
let calRecord = null, calRecordFor = "", calRecordStamp = 0;
const events = [];          // newest first: { t, text, cls }
let prev = null;            // previous status digest, to turn changes into events
let inspectorKey = "";

const STATE_WORDS = { idle: "Idle", active: "Moving", disabled: "Disabled (not driven)" };
const human = s => !s ? "–" : (STATE_WORDS[s] || (s[0].toUpperCase() + s.slice(1)));
const nowS = () => Date.now() / 1000;
const isTyping = el => el && (el.matches("input, textarea, select") || el.isContentEditable);
const logicalOf = (x, y) => {
  const M = status?.world?.physical_to_logical; if (!M) return null;
  return [M[0][0] * x + M[0][1] * y + M[0][2], M[1][0] * x + M[1][1] * y + M[1][2]];
};
const unitScale = () => { const M = status?.world?.physical_to_logical; return M ? Math.hypot(M[0][0], M[1][0]) : 1; };
const headingUnit = () => (status?.world?.logical?.heading_unit === "rad" ? " rad" : "°");
const fmtH = v => v == null ? "–" : headingUnit() === "°" ? `${(((v % 360) + 360) % 360).toFixed(0)}°` : `${v.toFixed(2)} rad`;
const enabledRobots = () => (serverCfg?.robots || []).filter(r => r.enabled);

// ---------------------------------------------------------------- panels
const ANCHORS = { camera: ["camera"], corners: ["setup", "sec-world"], assign: ["setup", "sec-assign"], robots: ["robots"],
  network: ["expert", "sec-network"], calibration: ["calibration"], scene: [""], world: ["setup", "sec-field"] };
function goStep(where) { const [p, a] = ANCHORS[where] || [""]; openPanel(p, a); }

function openPanel(name, anchor) {
  currentPanel = name || "";
  const drawer = $("#drawer");
  drawer.hidden = !currentPanel;
  document.body.classList.toggle("has-drawer", !!currentPanel);
  $$(".panel").forEach(p => { p.hidden = p.id !== "panel-" + currentPanel; });
  $$(".rail button").forEach(b => {
    const on = (b.dataset.panel || "") === currentPanel;
    b.classList.toggle("active", on);
    if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  if (currentPanel) $("#drawer-title").textContent = $("#panel-" + currentPanel).dataset.title;
  if (currentPanel === "expert") { loadNetwork().catch(() => {}); loadControllers().catch(() => {}); }
  if (currentPanel === "setup") { prefillWorldDims(); renderIdentTable(); stepsKey = ""; renderSteps(); }
  if (currentPanel === "calibration") renderCalibrationPanel(true);
  if (currentPanel === "camera") { mobileKey = ""; camKey = ""; renderMobile(); renderCameraTable(); }
  updateVideo();
  history.replaceState(null, "", currentPanel ? `#${currentPanel}${anchor ? "/" + anchor : ""}` : location.pathname);
  if (anchor) {
    const a = document.getElementById(anchor);
    if (a) { a.scrollIntoView({ block: "start" }); const d = a.nextElementSibling; if (d && d.tagName === "DETAILS") d.open = true; }
  } else if (currentPanel) $(".drawer-body").scrollTop = 0;
}
$$(".rail button").forEach(b => b.addEventListener("click", () => openPanel(b.dataset.panel === currentPanel ? "" : b.dataset.panel)));
$("#drawer-close").addEventListener("click", () => openPanel(""));
$(".mark").addEventListener("click", e => { e.preventDefault(); openPanel(""); selectRobot(null); });
$("#showlog").addEventListener("click", () => openPanel("expert", "sec-log"));

// ---------------------------------------------------------------- modes
function setMode(m) {
  mode = m; document.body.dataset.mode = m;
  $$(".modes button").forEach(b => b.setAttribute("aria-checked", String(b.dataset.mode === m)));
  if (m === "setup" && !currentPanel) openPanel("setup");
  if (m === "run" && currentPanel === "setup") openPanel("");
  try { localStorage.setItem("mode", m); } catch {}
  Scene.invalidate(); drawScene();
}
$$(".modes button").forEach(b => b.addEventListener("click", () => setMode(b.dataset.mode)));

// ---------------------------------------------------------------- layers and video (one MJPEG stream at most)
function streamUrl() { return "/api/stream.mjpg" + (previewCamera ? "?camera=" + encodeURIComponent(previewCamera) : ""); }
function updateVideo() {
  const camPanel = currentPanel === "camera";
  const show = layers.video || camPanel;
  const big = show && (videoBig || camPanel);
  const img = $("#video"), want = show ? streamUrl() : "";
  if ((img.dataset.src || "") !== want) {
    img.dataset.src = want;
    if (want) img.src = want; else img.removeAttribute("src");
  }
  $("#pipbox").hidden = !show;
  $("#stage").classList.toggle("videobig", big);
  Scene.invalidate(); drawScene();
}
function setLayer(k, on) {
  layers[k] = on;
  $$(`.layer[data-layer="${k}"]`).forEach(b => b.setAttribute("aria-pressed", String(on)));
  try { localStorage.setItem("layers", JSON.stringify(layers)); } catch {}
  if (k === "video") updateVideo(); else { Scene.invalidate(); drawScene(); }
}
$$(".layer").forEach(b => b.addEventListener("click", () => setLayer(b.dataset.layer, !layers[b.dataset.layer])));
$("#swapvideo").addEventListener("click", () => { videoBig = !videoBig; updateVideo(); });
$("#video").addEventListener("error", () => { $("#videoinfo").textContent = "no image"; });

// ---------------------------------------------------------------- scene
function drawScene() {
  if (!status || !serverCfg) return;
  const t = nowS(), tr = {};
  for (const [n, list] of Object.entries(trails)) tr[n] = list.filter(p => t - p[2] < 20);
  Scene.update(status, serverCfg, selected, layers, tr);
}
function recordTrails() {
  const t = nowS();
  for (const [n, o] of Object.entries(status.world.robots)) {
    if (!o.visible) continue;
    const list = trails[n] || (trails[n] = []);
    const last = list[list.length - 1];
    if (!last || Math.hypot(o.x - last[0], o.y - last[1]) > 0.005) list.push([o.x, o.y, t]);
    while (list.length && t - list[0][2] > 20) list.shift();
  }
}
function selectRobot(name) {
  if (name && !status?.world?.robots?.[name] && !serverCfg?.robots?.some(r => r.name === name)) name = null;
  selected = name; setPicking(false); stopDrive();
  hist = null; inspectorKey = "";
  try { localStorage.setItem("selected", name || ""); } catch {}
  renderInspector(); drawScene();
  if (name) fetchHistory();
}
function setPicking(on) {
  picking = on && !!selected;
  Scene.setPicking(picking);
  const hint = $("#hint");
  hint.hidden = !picking;
  hint.textContent = picking ? `Click on the field where ${selected} should go. Esc to cancel.` : "";
  const b = $("#act-goto"); if (b) b.setAttribute("aria-pressed", String(picking));
}
async function pickPoint(x, y) {
  const name = selected; setPicking(false);
  try {
    await api("POST", `/api/robots/${name}/goto`, { x, y, frame: "physical" });
    const l = logicalOf(x, y);
    toast(`${name} is going to (${l ? l[0].toFixed(0) + ", " + l[1].toFixed(0) : x.toFixed(2) + ", " + y.toFixed(2)}).`);
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- status sentence, alerts, events
function sentence() {
  const s = status, w = s.world, hl = s.health;
  const robots = enabledRobots(), seen = robots.filter(r => w.robots[r.name]?.visible).length;
  const gamaOn = s.gama.last_request_age !== null && s.gama.last_request_age < 2;
  const missing = w.world_tags_expected.filter(i => !w.world_tags_visible.includes(i));
  let lead, cls;
  if (hl.estop) { lead = "Stopped"; cls = "bad"; }
  else if (!hl.camera_ok) { lead = "No camera image"; cls = "bad"; }
  else if (!w.valid) { lead = "Field not located"; cls = "warn"; }
  else if (robots.length && seen < robots.length) { lead = "Robot missing"; cls = "warn"; }
  else if (gamaOn) { lead = "Running"; cls = "ok"; }
  else { lead = "Ready"; cls = "ok"; }
  const parts = [`${seen}/${robots.length} robots seen`];
  parts.push(w.valid ? `field located from ${w.world_tags_visible.length} tags` + (w.reprojection_error != null ? ` (±${(w.reprojection_error * 1000).toFixed(0)} mm)` : "")
    : `${w.world_tags_visible.length} of ${w.world_tags_expected.length} boundary tags seen`);
  if (hl.camera_ok) parts.push(`${fmt(hl.fps, 0)} fps`);
  parts.push(gamaOn ? "GAMA running" : s.gama.last_request_age !== null ? "GAMA silent" : "GAMA not connected");
  const el = $("#sentence"); el.innerHTML = "";
  el.append(h("b", { class: cls }, lead), ...parts.map(p => h("span", {}, p)));
  if (missing.length && w.valid) el.title = "Boundary tags not seen now: " + missing.join(", ");
  document.title = `${lead} · Tango middleware`;
}

let alertsKey = "";
function renderAlerts() {
  const s = status, w = s.world, list = [];
  if (s.health.estop) list.push({ k: "estop", cls: "bad", text: "All robots are stopped. To let them move again, press and hold the stop button for one second." });
  if (!s.health.camera_ok) list.push({ k: "cam", cls: "bad", text: `No camera image${s.camera.error ? ": " + s.camera.error : ""}.`, act: ["Camera", () => openPanel("camera")] });
  else if (!w.valid && w.world_tags_expected.length) list.push({ k: "field", cls: "warn", text: `The field is not located: ${w.world_tags_visible.length} of ${w.world_tags_expected.length} boundary tags seen, at least 4 are needed.`, act: ["Setup", () => openPanel("setup", "sec-world")] });
  for (const r of enabledRobots()) {
    const o = w.robots[r.name];
    if (o && o.ever_seen && !o.visible && o.age > 0.5) {
      const l = o.logical;
      list.push({ k: "lost:" + r.name, cls: "bad", name: r.name,
        text: `${r.name} is lost: tag not seen for ${o.age.toFixed(1)} s, last seen at (${l.x.toFixed(0)}, ${l.y.toFixed(0)}). It is stopped until it is seen again.`,
        act: ["Show", () => selectRobot(r.name)] });
    }
  }
  const box = $("#alerts");
  const key = list.map(a => a.k).join("|");
  if (key !== alertsKey) {
    alertsKey = key; box.innerHTML = "";
    for (const a of list) box.append(h("div", { class: "alert " + a.cls, "data-k": a.k }, h("p", {}, a.text),
      a.act ? h("button", { class: "ghost small", onclick: a.act[1] }, a.act[0]) : null));
  } else list.forEach(a => { const p = box.querySelector(`[data-k="${CSS.escape(a.k)}"] p`); if (p && p.textContent !== a.text) p.textContent = a.text; });
  $("#pip-camera").hidden = s.health.camera_ok && !(s.checks && s.checks.overall === "bad");
}

function pushEvent(text, cls = "") {
  events.unshift({ t: new Date(), text, cls });
  if (events.length > 200) events.pop();
  const ol = $("#events"); ol.innerHTML = "";
  for (const e of events.slice(0, 6)) ol.append(h("li", { class: e.cls }, h("time", {}, e.t.toLocaleTimeString("en-GB")), " ", e.text));
}
function diffEvents() {
  const s = status, w = s.world;
  const cur = { estop: s.health.estop, cam: s.health.camera_ok, field: w.valid,
    gama: s.gama.last_request_age !== null && s.gama.last_request_age < 2, robots: {}, jobs: {} };
  for (const [n, o] of Object.entries(w.robots)) cur.robots[n] = { v: o.visible, age: o.age };
  for (const [n, c] of Object.entries(s.control.robots)) cur.jobs[n] = c.calibration_job ? `${c.calibration_job.procedure}:${c.calibration_job.status}` : "";
  if (prev) {
    if (cur.estop !== prev.estop) pushEvent(cur.estop ? "Emergency stop engaged" : "Emergency stop released", cur.estop ? "bad" : "");
    if (cur.cam !== prev.cam) pushEvent(cur.cam ? "Camera image back" : "Camera image lost", cur.cam ? "" : "bad");
    if (cur.field !== prev.field) pushEvent(cur.field ? "Field located" : "Field lost (too few boundary tags)", cur.field ? "" : "warn");
    if (cur.gama !== prev.gama) pushEvent(cur.gama ? "GAMA requests arriving" : "GAMA went silent", "");
    for (const [n, r] of Object.entries(cur.robots)) {
      const p = prev.robots[n]; if (!p) continue;
      if (p.v && !r.v) pushEvent(`${n} tag lost`, "warn");
      if (!p.v && r.v && p.age != null) pushEvent(`${n} seen again after ${p.age.toFixed(1)} s`);
    }
    for (const [n, j] of Object.entries(cur.jobs)) {
      if (j === prev.jobs[n] || !j) continue;
      const [proc, st] = j.split(":");
      if (st === "done") pushEvent(`${n}: ${proc === "identify" ? "identification" : "calibration"} done`);
      if (st === "failed") pushEvent(`${n}: ${proc === "identify" ? "identification" : "calibration"} failed`, "bad");
      if (st === "running") pushEvent(`${n}: ${proc === "identify" ? "identification" : "calibration (" + proc + ")"} started`);
    }
  } else pushEvent("Connected to the middleware");
  prev = cur;
}

// ---------------------------------------------------------------- emergency stop: one press engages, a held press releases
let holdTimer = null;
const estopBtn = $("#estop");
function renderEstop() {
  const on = !!status?.health?.estop;
  estopBtn.classList.toggle("on", on);
  estopBtn.setAttribute("aria-pressed", String(on));
  estopBtn.querySelector(".estop-label").textContent = on ? "Stopped · hold to release" : "Stop all";
  estopBtn.querySelector("kbd").hidden = on;
}
function engage() { if (!status?.health?.estop) { api("POST", "/api/estop", { on: true }).catch(e => toast(e.message, true)); status && (status.health.estop = true); renderEstop(); } }
function holdStart(ev) {
  if (!status?.health?.estop) { engage(); return; }
  if (holdTimer) return;
  ev && ev.preventDefault && ev.preventDefault();
  estopBtn.classList.add("holding");
  holdTimer = setTimeout(() => {
    holdTimer = null; estopBtn.classList.remove("holding");
    api("POST", "/api/estop", { on: false }).catch(e => toast(e.message, true));
  }, 1000);
}
function holdEnd() { if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; } estopBtn.classList.remove("holding"); }
let lastPress = 0;
estopBtn.addEventListener("pointerdown", e => { lastPress = Date.now(); holdStart(e); });
["pointerup", "pointerleave", "pointercancel"].forEach(e => estopBtn.addEventListener(e, holdEnd));
estopBtn.addEventListener("keydown", e => { if ((e.key === "Enter") && !e.repeat) { lastPress = Date.now(); holdStart(e); } });
estopBtn.addEventListener("keyup", e => { if (e.key === "Enter") holdEnd(); });
// a click with no press before it (assistive technology, synthetic click) engages; releasing always needs the hold
estopBtn.addEventListener("click", e => { e.preventDefault(); if (Date.now() - lastPress > 600) engage(); });

document.addEventListener("keydown", e => {
  if (e.key === " " && !isTyping(e.target) && e.target !== estopBtn) { e.preventDefault(); engage(); return; }
  if (e.key === " " && e.target === estopBtn && !e.repeat) { e.preventDefault(); holdStart(e); return; }
  if (e.key === "Escape") {
    if (picking) setPicking(false);
    else if (mode === "present") setMode("run");
    else if (currentPanel) openPanel("");
    else if (selected) selectRobot(null);
  }
}, true);
document.addEventListener("keyup", e => { if (e.key === " " && e.target === estopBtn) holdEnd(); }, true);

// ---------------------------------------------------------------- inspector
function robotState(n) {
  const o = status.world.robots[n] || {}, c = status.control.robots[n] || {};
  if (!o.ever_seen) return { text: "Never seen by the camera", cls: "warn" };
  if (!o.visible) return { text: `Lost ${o.age != null ? o.age.toFixed(1) + " s ago" : ""}`, cls: "bad" };
  const st = c.status || "idle";
  if (st === "active" && c.request && !c.request.stop) {
    return { text: `Moving · ${(c.request.speed * unitScale()).toFixed(1)} u/s, heading ${fmtH(headingLogical(c.request.heading))}`, cls: "ok" };
  }
  return { text: human(st), cls: st.startsWith("calibration") || st.startsWith("go-to") || st.startsWith("identification") ? "warn" : "" };
}
function headingLogical(a) {
  const M = status.world.physical_to_logical; if (!M) return a * 180 / Math.PI;
  const dx = M[0][0] * Math.cos(a) + M[0][1] * Math.sin(a), dy = M[1][0] * Math.cos(a) + M[1][1] * Math.sin(a);
  const hh = Math.atan2(dy, dx);
  return headingUnit() === "°" ? hh * 180 / Math.PI : hh;
}

function renderInspector() {
  const box = $("#inspector");
  if (!status || !serverCfg) return;
  if (!selected) {
    const robots = serverCfg.robots;
    const key = "overview:" + JSON.stringify(robots.map(r => [r.name, r.enabled]));
    if (key !== inspectorKey) {
      inspectorKey = key; box.innerHTML = "";
      box.append(h("h2", {}, "Robots"),
        robots.length ? h("ul", { class: "robotlist" }, robots.map(r => h("li", {},
          h("button", { class: "robotrow", onclick: () => selectRobot(r.name) },
            h("span", { class: "dot", "data-live": "dot:" + r.name }), h("b", {}, r.name),
            h("span", { class: "detail", "data-live": "state:" + r.name }), h("span", { class: "coords", "data-live": "pos:" + r.name })))))
          : h("p", { class: "note" }, "No robot yet. Open Setup to find them."),
        h("p", { class: "note" }, "Select a robot on the scene or in this list to drive it, send it home or see its calibration."),
        h("h2", {}, "Field"), h("dl", { class: "kv", id: "fieldkv" }));
    }
    for (const r of robots) {
      const st = robotState(r.name), o = status.world.robots[r.name];
      const set = (k, v, cls) => { const e = box.querySelector(`[data-live="${k}:${r.name}"]`); if (e) { e.textContent = v; if (cls !== undefined) e.className = (k === "dot" ? "dot " : "detail ") + cls; } };
      set("dot", "", st.cls || "idle"); set("state", r.enabled ? st.text : "Disabled", st.cls);
      set("pos", o && o.ever_seen ? `${o.logical.x.toFixed(0)}, ${o.logical.y.toFixed(0)}` : "");
    }
    const w = status.world, kv = $("#fieldkv"); kv.innerHTML = "";
    const row = (k, v, cls) => kv.append(h("dt", {}, k), h("dd", { class: cls || "" }, v));
    row("Field", w.valid ? `located, ±${fmt((w.reprojection_error || 0) * 1000, 0)} mm` : "not located", w.valid ? "" : "warn");
    const missing = w.world_tags_expected.filter(i => !w.world_tags_visible.includes(i));
    row("Boundary tags", `${w.world_tags_visible.length} of ${w.world_tags_expected.length} seen${missing.length ? " · missing " + missing.join(", ") : ""}`, missing.length ? "warn" : "");
    row("GAMA world", `${w.logical.width} × ${w.logical.height}, heading in ${w.logical.heading_unit}`);
    row("GAMA", status.gama.last_request_age !== null ? `last request ${fmt(status.gama.last_request_age, 1)} s ago` : "no request yet");
    row("ROS", status.bus.kind === "ros2" ? "ROS 2" : "no ROS 2 (loopback)", status.bus.kind === "ros2" ? "" : "warn");
    if (w.unknown_tags.length) row("Unknown tags", w.unknown_tags.join(", "), "warn");
    return;
  }
  const n = selected, rc = serverCfg.robots.find(r => r.name === n);
  if (inspectorKey !== "robot:" + n) {
    inspectorKey = "robot:" + n; box.innerHTML = "";
    const unit = draft?.logical?.heading_unit || "deg";
    const spd = h("input", { type: "number", step: "any", value: "5", class: "num", id: "drv-speed" });
    const hdg = h("input", { type: "number", step: "any", value: "0", class: "num", id: "drv-heading" });
    const holdBtn = h("button", { class: "primary hold", id: "drv-hold" }, "Hold to drive");
    holdBtn.addEventListener("pointerdown", e => { e.preventDefault(); startDrive(); });
    ["pointerup", "pointerleave", "pointercancel"].forEach(ev => holdBtn.addEventListener(ev, stopDrive));
    holdBtn.addEventListener("keydown", e => { if (e.key === "Enter" && !e.repeat) startDrive(); });
    holdBtn.addEventListener("keyup", e => { if (e.key === "Enter") stopDrive(); });
    box.append(
      h("div", { class: "insp-head" }, h("h2", {}, n),
        h("button", { class: "icon ghost", title: "Back to the overview (Esc)", "aria-label": "Close the robot details", onclick: () => selectRobot(null) }, svgIcon("i-close"))),
      h("p", { class: "state", "data-live": "state" }),
      h("dl", { class: "kv", "data-live": "kv" }),
      h("div", { class: "actions" },
        h("button", { id: "act-goto", "aria-pressed": "false", onclick: () => setPicking(!picking) }, "Go to a point"),
        h("button", { onclick: sendHome, "data-live": "home" }, "Send home"),
        h("button", { class: "ghost", onclick: setHomeHere }, "Set home here"),
        h("button", { class: "ghost", onclick: stopOne }, "Stop this robot")),
      h("details", { class: "fold drive", id: "drivefold" }, h("summary", {}, "Drive by hand"),
        h("div", { class: "row" }, h("label", {}, "Speed ", spd, " u/s"), h("label", {}, "Heading ", hdg, unit === "deg" ? " °" : " rad")),
        h("div", { class: "row" }, holdBtn, h("span", { class: "note" }, "The robot moves only while the button is held."))),
      h("h3", {}, "Calibration"),
      h("div", { id: "insp-cal" }),
      h("h3", {}, "Tracking, last minute"),
      h("div", { id: "insp-track" }, h("p", { class: "note" }, "Collecting…")),
      h("div", { class: "row" },
        h("button", { class: "ghost", onclick: () => { calRobot = n; openPanel("calibration"); } }, "Calibrate"),
        h("button", { class: "ghost", onclick: () => { openPanel("robots"); const c = document.getElementById("robot-" + n); c && c.scrollIntoView({ block: "start" }); } }, "All settings")));
    calRecordFor = ""; loadCalRecord(n).then(() => renderInspectorCal());
  }
  // live values
  const o = status.world.robots[n] || {}, c = status.control.robots[n] || {}, p = status.presence[n] || {};
  const st = robotState(n);
  const stEl = box.querySelector('[data-live="state"]'); stEl.textContent = rc && !rc.enabled ? "Disabled: tracked, never driven" : st.text; stEl.className = "state " + (st.cls || "");
  const kv = box.querySelector('[data-live="kv"]'); kv.innerHTML = "";
  const row = (k, v, cls) => kv.append(h("dt", {}, k), h("dd", { class: cls || "" }, v));
  row("Position", o.ever_seen ? `${o.logical.x.toFixed(1)}, ${o.logical.y.toFixed(1)}` : "–");
  row("Heading", o.ever_seen ? fmtH(o.logical.heading) : "–");
  row("Speed", o.ever_seen ? `${(o.logical.speed || 0).toFixed(1)} u/s` : "–");
  row("Tag", rc && rc.tag_id >= 0 ? String(rc.tag_id) : "not assigned", rc && rc.tag_id >= 0 ? "" : "warn");
  // with several cameras: which ones see it, and the tag height triangulation measured
  const fu = (status.cameras || []).length > 1 && status.fusion ? status.fusion[n] : null;
  if (fu) {
    const hm = fu.tag_height_measured;
    row("Seen by", (fu.cameras && fu.cameras.length ? fu.cameras.join(", ") : "no camera") + (fu.method === "triangulated" ? " · triangulated" : ""),
      fu.cameras && fu.cameras.length ? "" : "warn");
    if (hm != null) row("Tag height", `${Math.abs(hm * 100) < 0.05 ? "0.0" : (hm * 100).toFixed(1)} cm, measured`);
  }
  if (rc?.home) row("Home", `${rc.home.x}, ${rc.home.y}${rc.home.heading != null ? " · " + fmtH(rc.home.heading) : ""}`);
  row("Listening", p.known ? (p.online ? "yes, on ROS" : "no subscriber") : "n/a (no ROS)", p.known && !p.online ? "bad" : "");
  const cmd = c.command || {};
  row("Command", cmd.wheels ? `left ${fmt(cmd.wheels[0], 2)}, right ${fmt(cmd.wheels[1], 2)}` : cmd.linear !== undefined ? `forward ${fmt(cmd.linear, 2)}, turn ${fmt(cmd.angular, 2)}` : "–");
  if (c.controller_error) row("Controller", "error, see Expert", "bad");
  const hb = box.querySelector('[data-live="home"]'); if (hb) hb.disabled = !rc?.home;
}
function svgIcon(id) { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("class", "ic"); s.setAttribute("aria-hidden", "true"); const u = document.createElementNS("http://www.w3.org/2000/svg", "use"); u.setAttribute("href", "#" + id); s.append(u); return s; }

let driveTimer = null;
function startDrive() {
  if (!selected || driveTimer) return;
  const n = selected, send = () => api("POST", `/api/robots/${n}/request`, { speed: Number($("#drv-speed").value), heading: Number($("#drv-heading").value), frame: "logical" })
    .catch(e => { stopDrive(); toast(e.message, true); });
  send(); driveTimer = setInterval(send, 200);
  $("#drv-hold")?.classList.add("on");
}
function stopDrive() {
  if (!driveTimer) return;
  clearInterval(driveTimer); driveTimer = null;
  $("#drv-hold")?.classList.remove("on");
  if (selected) api("POST", `/api/robots/${selected}/request`, { stop: true }).catch(() => {});
}
async function sendHome() {
  const rc = serverCfg.robots.find(r => r.name === selected); if (!rc?.home) return toast("No home position yet: put the robot at its start spot, then Set home here.", true);
  const body = { x: rc.home.x, y: rc.home.y }; if (rc.home.heading != null) body.heading = rc.home.heading;
  try { await api("POST", `/api/robots/${selected}/goto`, body); toast(`${selected} is going home.`); } catch (e) { toast(e.message, true); }
}
async function setHomeHere() {
  if (dirty) return toast("Apply the pending changes first.", true);
  try { await api("POST", `/api/robots/${selected}/home_here`); await loadConfig(true); toast(`Home of ${selected} set to its current position.`); } catch (e) { toast(e.message, true); }
}
async function stopOne() {
  stopDrive();
  await api("DELETE", `/api/robots/${selected}/goto`).catch(() => {});
  await api("POST", `/api/robots/${selected}/request`, { stop: true }).catch(e => toast(e.message, true));
}

async function fetchHistory() {
  if (!selected || mode === "present") return;
  try { hist = await api("GET", `/api/robots/${selected}/history?seconds=60`); renderTracking(); } catch {}
}
function renderTracking() {
  const box = $("#insp-track"); if (!box || !hist) return;
  box.innerHTML = "";
  if (hist.t.length < 3) { box.append(h("p", { class: "note" }, "Collecting…")); return; }
  const err = hist.heading_error.map(v => v == null ? null : v * 180 / Math.PI);
  const k = unitScale();
  const hasReq = err.some(v => v !== null);
  if (hasReq) {
    const valid = err.filter(v => v !== null), rms = Math.sqrt(valid.reduce((a, v) => a + v * v, 0) / valid.length);
    box.append(h("p", { class: "note" }, `Heading error while driving: ${rms.toFixed(0)}° on average. The band is ±10°.`),
      Charts.series({ t: hist.t, lines: [{ values: err, cls: "ink", label: "requested − measured" }], yLabel: "heading error (°)", symmetric: true, band: 10, w: 300, h: 130 }));
  }
  box.append(Charts.series({ t: hist.t, lines: [
    { values: hist.speed.map((v, i) => hist.visible[i] ? v * k : null), cls: "ink", label: "measured" },
    { values: hist.request_speed.map(v => v == null ? null : Math.abs(v) * k), cls: "red dashed", label: "requested" }],
    yLabel: "speed (u/s)", w: 300, h: 120 }));
  const lostN = hist.visible.filter(v => !v).length;
  if (lostN) box.append(h("p", { class: "note warn" }, `Tag not seen during ${(lostN / 10).toFixed(1)} s of the last minute (gaps in the lines).`));
}

// ---------------------------------------------------------------- calibration (panel and inspector)
async function loadCalRecord(name, force) {
  if (!name) return null;
  if (!force && calRecordFor === name && nowS() - calRecordStamp < 2) return calRecord;
  try { calRecord = (await api("GET", `/api/robots/${name}/calibration`)).job; } catch { calRecord = null; }
  calRecordFor = name; calRecordStamp = nowS();
  return calRecord;
}
function calCaption(rc) {
  const c = rc.calibration || {}, wheels = rc.output.type === "wheels";
  if (!c.calibrated_at) return "Not calibrated yet: the robot uses default values, its moves will be approximate.";
  const when = new Date(c.calibrated_at); const d = isNaN(when) ? c.calibrated_at : when.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  return `Calibrated ${d} · ` + (wheels ? `wheel base ${(c.wheel_base * 1000).toFixed(0)} mm · dead zone ${c.wheel_deadband.toFixed(2)}` : `dead zone ${c.linear_deadband.toFixed(2)} · drift ${(c.drift_per_meter * 180 / Math.PI).toFixed(1)}°/m`);
}
function modelFn(rc, kind) {
  const c = rc.calibration || {}, wheels = rc.output.type === "wheels";
  if (kind === "linear") { const g = wheels ? c.wheel_gain : c.linear_gain, d = wheels ? c.wheel_deadband : c.linear_deadband; return u => Math.max(0, (u - d) / g); }
  if (wheels) { const g = c.wheel_gain, d = c.wheel_turn_deadband ?? c.wheel_deadband, b = c.wheel_base; return u => Math.max(0, (u - d) / g) * 2 / b; }
  return u => Math.max(0, (u - c.angular_deadband) / c.angular_gain);
}
function quality(resid, fitk, xmax) {
  if (!resid || !resid.length) return null;
  const rms = Math.sqrt(resid.reduce((a, v) => a + v * v, 0) / resid.length), top = Math.max(1e-6, fitk * xmax);
  const pct = 100 * rms / top;
  return { rms, pct, word: pct < 8 ? "good" : pct < 18 ? "fair" : "poor", cls: pct < 8 ? "ok" : pct < 18 ? "warn" : "bad" };
}
function calCharts(rc, rec, small) {
  const out = [], w = small ? 300 : 380, hh = small ? 150 : 200, data = rec?.data || {};
  const lin = data.linear, ang = data.angular;
  const readFit = (d, lab, unit, kind) => {
    const pts = d.points.map(p => ({ x: p.u, y: kind === "linear" ? p.v : p.omega, used: p.used }));
    const q = d.fit ? quality(d.residuals, d.fit.k, Math.max(...pts.map(p => Math.abs(p.x)))) : null;
    out.push(h("figure", { class: "fig" },
      h("figcaption", {}, h("b", {}, lab), q ? h("span", { class: "fitq" }, ` · fit ${q.word}: typical error ${kind === "linear" ? (q.rms * 1000).toFixed(1) + " mm/s" : (q.rms * 180 / Math.PI).toFixed(1) + " °/s"}, ${q.pct < 1 ? "under 1" : q.pct.toFixed(0)} % of top speed`) : null),
      Charts.fit({ points: pts, fit: d.fit, xLabel: "raw command", yLabel: unit, w, h: hh })));
  };
  if (lin) readFit(lin, "Forward speed for each command", "m/s", "linear");
  if (ang) readFit(ang, "Turn rate for each command", "rad/s", "angular");
  if (!lin && !ang) {
    out.push(h("figure", { class: "fig" }, h("figcaption", {}, h("b", {}, "Forward speed for each command"), h("span", { class: "note" }, " · model from the saved values")),
      Charts.fit({ points: [], model: modelFn(rc, "linear"), xLabel: "raw command", yLabel: "m/s", w, h: hh, xMax: rc.calibration?.max_raw || 1 })));
  }
  if (!small) {
    if (data.wheels) out.push(h("figure", { class: "fig" }, h("figcaption", {}, h("b", {}, "Each wheel alone"), h("span", { class: "note" }, ` · raw command ${data.wheels.raw}`)),
      Charts.wheels({ rates: { left: avg(data.wheels.rates.left), right: avg(data.wheels.rates.right) }, scale: rec.result?.right_wheel_scale })));
    if (data.heading_offset) out.push(h("p", { class: "note" }, `The tag is turned ${Math.abs(data.heading_offset.value_deg).toFixed(1)}° from the robot's front (two runs gave ${data.heading_offset.estimates_deg.map(v => v.toFixed(1) + "°").join(" and ")}); the middleware corrects it.`));
    if (rec?.track?.length > 2) out.push(h("figure", { class: "fig" }, h("figcaption", {}, h("b", {}, "Path during the run")), Charts.path({ track: rec.track, w, h: 220 })));
  }
  return out;
}
const avg = a => (a && a.length ? a.reduce((x, y) => x + y, 0) / a.length : 0);
function renderInspectorCal() {
  const box = $("#insp-cal"); if (!box || !selected) return;
  const rc = serverCfg.robots.find(r => r.name === selected); if (!rc) return;
  box.innerHTML = "";
  box.append(h("p", { class: "note" }, calCaption(rc)), ...calCharts(rc, calRecordFor === selected ? calRecord : null, true));
}

let calKey = "";
async function renderCalibrationPanel(force) {
  if (currentPanel !== "calibration" || !serverCfg) return;
  const sel = $("#calrobot");
  const names = serverCfg.robots.map(r => r.name);
  if (!calRobot || !names.includes(calRobot)) calRobot = selected && names.includes(selected) ? selected : names[0];
  if (force || sel.options.length !== names.length) {
    sel.innerHTML = ""; names.forEach(n => sel.append(h("option", { value: n, selected: n === calRobot }, n)));
    const ps = $("#calproc"); if (!ps.options.length) {
      for (const [k, d] of Object.entries(procedures?.procedures || {})) ps.append(h("option", { value: k, title: d, selected: k === "full" }, k === "full" ? "Full calibration" : `${k}: ${d}`));
      $("#calopts").value = JSON.stringify(procedures?.default_options || {}, null, 1);
    }
  }
  if (!calRobot) { $("#calsummary").textContent = "No robot to calibrate yet."; return; }
  const rc = serverCfg.robots.find(r => r.name === calRobot);
  $("#calsummary").textContent = calCaption(rc);
  const job = status?.control?.robots?.[calRobot]?.calibration_job;
  const running = job && job.status === "running" && job.procedure !== "identify";
  $("#calstart").disabled = !!running; $("#calcancel").disabled = !running;
  const jb = $("#caljob"); jb.innerHTML = "";
  if (job && job.procedure !== "identify") {
    jb.append(h("p", { class: "jobline " + (job.status === "done" ? "ok" : job.status === "running" ? "warn" : "bad") },
      job.status === "running" ? `Running: ${job.phase}…` : job.status === "done" ? "Last run finished and applied." : job.status === "cancelled" ? "Last run cancelled." : `Last run failed: ${job.error || ""}`));
  }
  const rec = await loadCalRecord(calRobot, force || running);
  const key = JSON.stringify([calRobot, rc.calibration, rec && [rec.status, rec.phase, rec.log?.length, rec.track?.length]]);
  if (key === calKey && !force) return;
  calKey = key;
  const ch = $("#calcharts"); ch.innerHTML = "";
  if (rec && rec.data && Object.keys(rec.data).length) ch.append(h("p", { class: "note" }, "Each dot is one measured run. The red line is the model the middleware now uses; the short line from each dot to it is that run's error, shorter is better."));
  ch.append(...calCharts(rc, rec, false));
  $("#callog").textContent = (rec?.log || []).join("\n") || "No run in this session.";
}
$("#calrobot").addEventListener("change", e => { calRobot = e.target.value; renderCalibrationPanel(true); });
$("#calstart").addEventListener("click", async () => {
  if (dirty && !confirm("Unapplied changes will be ignored by the calibration. Continue?")) return;
  let options = {}; try { options = JSON.parse($("#calopts").value || "{}"); } catch { return toast("The procedure options are not valid JSON.", true); }
  try { await api("POST", `/api/robots/${calRobot}/calibrate`, { procedure: $("#calproc").value, options }); renderCalibrationPanel(true); } catch (e) { toast(e.message, true); }
});
$("#calcancel").addEventListener("click", () => api("DELETE", `/api/robots/${calRobot}/calibrate`).catch(e => toast(e.message, true)));

// ---------------------------------------------------------------- polling
async function pollStatus() {
  try { status = await api("GET", "/api/status"); }
  catch { $("#sentence").innerHTML = ""; $("#sentence").append(h("b", { class: "bad" }, "Middleware unreachable"), h("span", {}, "is it still running?")); return; }
  renderStatus(); recordTrails(); sentence(); renderEstop(); renderAlerts(); diffEvents();
  drawScene(); renderInspector();
  renderSteps();
  const stepsBad = $$("#steps .step").filter(li => !li.classList.contains("ok")).length;
  $("#pip-setup").hidden = !stepsBad;
  if (currentPanel === "setup") renderIdentTable();
  if (currentPanel === "camera") { renderMobile(); renderCameraTable(); }
  if (currentPanel === "calibration") renderCalibrationPanel(false);
  const vi = $("#videoinfo"); const cam = (status.cameras || []).find(c => c.name === (previewCamera || serverCfg.camera.name));
  vi.textContent = cam ? `${cam.name} · ${cam.error ? "no image" : fmt(cam.fps, 0) + " fps"}` : "camera";
  const job = selected && status.control.robots[selected]?.calibration_job;
  if (job && job.status === "running" && job.procedure !== "identify") loadCalRecord(selected, true).then(renderInspectorCal);
}

(async function init() {
  try {
    schema = await api("GET", "/api/config/schema");
    procedures = await api("GET", "/api/calibration/procedures");
    controllers = await api("GET", "/api/controllers");
    await loadConfig(true);
    await loadControllers();
  } catch (e) { toast("Cannot reach the middleware: " + e.message, true); }
  try { Object.assign(layers, JSON.parse(localStorage.getItem("layers") || "{}")); } catch {}
  for (const k of Object.keys(layers)) $$(`.layer[data-layer="${k}"]`).forEach(b => b.setAttribute("aria-pressed", String(layers[k])));
  Scene.init($("#plan"), { onSelect: selectRobot, onPick: pickPoint, onResize: drawScene,
    reserve: () => { const b = $("#pipbox"); if (b.hidden || $("#stage").classList.contains("videobig")) return null;
      return innerWidth <= 640 ? { top: b.offsetTop + b.offsetHeight } : { w: b.offsetWidth + 14, h: b.offsetHeight + 14 }; } });
  let m = "run"; try { m = localStorage.getItem("mode") || "run"; } catch {}
  const hm = location.hash.match(/^#(\w+)(?:\/([\w-]+))?/);
  await pollStatus();
  setMode(m === "present" ? "run" : m);
  if (hm && $("#panel-" + hm[1])) openPanel(hm[1], hm[2]); else updateVideo();
  let s0 = ""; try { s0 = localStorage.getItem("selected") || ""; } catch {}
  if (s0) selectRobot(s0); else renderInspector();
  setInterval(pollStatus, 500);
  setInterval(pollLogs, 1000); pollLogs();
  setInterval(() => { if (!dirty && !isTyping(document.activeElement)) loadConfig(false).catch(() => {}); }, 3000);
  setInterval(() => { if (currentPanel === "expert") loadNetwork().catch(() => {}); }, 2000);
  setInterval(fetchHistory, 1000);
})();
