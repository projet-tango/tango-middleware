"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const escapeHTML = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const e = escapeHTML, copy = v => v === undefined ? undefined : JSON.parse(JSON.stringify(v));
const pretty = s => s.replaceAll("_", " ").replace(/^./, c => c.toUpperCase());
const fmt = (v, digits = 1) => v === null || v === undefined || !Number.isFinite(Number(v)) ? "—" : Number(v).toFixed(digits);
const steps = [["project","Projects"],["sources","Video sources"],["tags","Read tags"],["field","Field corners"],["camera","Camera placement"],["robots","Robots"],["gama","GAMA"],["recognition","Recognition"],["run","Installation"]];
let cfg, schema, status, project, projectList = [], trialData = {current:null,trials:[]};
let step = "project", selectedCamera, selectedRobot, cameraTab = "image", robotTab = "prepare", allCameras = false;
let scan = null, corner = 0, fieldWidth = 1.6, fieldHeight = 1, cornerIds = [], cropMode = false;
let robotTagCandidates = [], preparationDraft = {};
let pending = new Map(), touched = new Map(), sending = null, applyTimer, messageTimer, booting = false, polling = false;
let version = 0, lastCfgAt = 0, lastTrialsAt = 0, driveTimer = null, applyError = null;
let measurementBaseline = null;
let cameraSetupOpen = false, scanVersion = 0;

async function api(method, url, body) {
  const response = await fetch(url, {method, headers: body === undefined ? {} : {"Content-Type":"application/json"}, body:body === undefined ? undefined : JSON.stringify(body)});
  let data; try { data = await response.json(); } catch { data = {}; }
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(Array.isArray(detail) ? detail.map(x => `${Array.isArray(x.loc) ? x.loc.join(".") : x.loc}: ${x.msg}`).join("; ") : detail || `Request failed (${response.status})`);
  }
  return data;
}
function message(text, error = false) {
  const el = $("#message"); el.textContent = text; el.classList.toggle("error", error); el.hidden = false;
  clearTimeout(messageTimer); messageTimer = setTimeout(() => el.hidden = true, error ? 10000 : 4500);
}
function get(path, obj = cfg) { return path.split(".").reduce((v,k) => v?.[k], obj); }
function set(path, value, obj = cfg) { const parts = path.split("."); const key = parts.pop(); let at = obj; for (const p of parts) at = at[p]; at[key] = copy(value); }
function dirty() { return touched.size > 0; }
function change(path, value) {
  if(JSON.stringify(get(path))===JSON.stringify(value))return;
  if(Object.values(status?.control?.robots||{}).some(r=>r.calibration_job?.status==="running")) {
    message("Finish or stop the robot procedure before changing installation settings.",true);render();return;
  }
  applyError = null;
  if (!dirty()) measurementBaseline = {status:copy(status), config:copy(cfg), at:Date.now()};
  if (!touched.has(path)) touched.set(path, copy(get(path)));
  set(path, value);
  if (JSON.stringify(value) === JSON.stringify(touched.get(path))) touched.delete(path);
  pending.set(path, ++version); clearTimeout(applyTimer); applyTimer = setTimeout(pushChanges, 300); updateChanges(); updateLive();
}
async function pushChanges() {
  if (sending) return sending;
  if (!pending.size) return;
  const batch = [...pending.entries()];
  const changes = batch.map(([path]) => ({path:path.split(".").map(p => /^\d+$/.test(p) ? Number(p) : p), value:copy(get(path))}));
  sending = api("PATCH", "/api/config/values", {changes}).then(async result => {
    for (const [path, v] of batch) if (pending.get(path) === v) pending.delete(path);
    const remaining = [...pending.keys()].map(path => [path,copy(get(path))]);
    cfg = result.config;
    for (const [path, value] of remaining) set(path, value);
    status = await api("GET", "/api/status");
    updateChanges();
    updateLive();
  }).catch(async err => {
    applyError = err;
    pending.clear(); touched.clear(); measurementBaseline = null;
    try { cfg = await api("GET", "/api/config"); render(); } catch {}
    message(err.message, true);
  }).finally(() => { sending = null; if (pending.size) pushChanges(); updateChanges(); });
  updateChanges(); return sending;
}
async function flush() { clearTimeout(applyTimer); while (sending || pending.size) await (sending || pushChanges()); if(applyError)throw applyError; }
async function keep() { await flush(); await api("POST", "/api/config/save"); touched.clear(); measurementBaseline = null; await refreshProject(); updateChanges(); updateLive(); }
async function undo() {
  await flush();
  const changes = [...touched].map(([path,value]) => ({path:path.split(".").map(p => /^\d+$/.test(p)?Number(p):p), value}));
  if (changes.length) cfg = (await api("PATCH", "/api/config/values", {changes})).config;
  touched.clear(); measurementBaseline = null; status=await api("GET","/api/status"); render(); message("Your setting changes were undone.");
}

function updateChanges() {
  const applying = !!sending || !!pending.size;
  const editing = dirty() || applying;
  const continueButton = $("#workspace > .next-step button");
  $("#guide-actions").hidden = !editing;
  $("#change-status").textContent = applying ? "Applying…" : editing ? "Applied live" : "";
  $("#keep-settings").disabled = applying;
  $("#undo-settings").disabled = applying;
  if (continueButton) continueButton.disabled = applying;
}

function camPath() { return selectedCamera === cfg.camera.name ? "camera" : `cameras.${cfg.cameras.findIndex(c => c.name === selectedCamera)}`; }
function camera() { return get(camPath()) || cfg.camera; }
function camStatus(name = selectedCamera) { return status?.cameras?.find(c => c.name === name); }
function cameras() { return [cfg.camera,...cfg.cameras]; }
function labelForSource(c) { return c.source === "synthetic" ? "Simulation · not an optical hardware test" : c.source === "mobile" ? "Phone camera" : `Video source ${c.source}`; }
function boundId(path) { return `setting-${path.replaceAll(".","-")}`; }
function number(path, label, unit = "", options = {}) {
  const value = get(path), id = boundId(path), {min,max,step:inc="any",help=""} = options;
  return `<div class="control"><div class="control-heading"><label for="${id}">${e(label)}</label><span class="value-unit"><input id="${id}" data-path="${e(path)}" type="number" value="${value ?? ""}" step="${inc}" ${min === undefined ? "" : `min="${min}"`} ${max === undefined ? "" : `max="${max}"`} ${help ? `aria-describedby="${id}-help"` : ""}>${e(unit)}</span></div>${help ? `<p id="${id}-help">${e(help)}</p>` : ""}</div>`;
}
function slider(path, label, min, max, inc, unit, help, ends = []) {
  const value = get(path), id = boundId(path), disabled = value === null || value === undefined;
  return `<div class="control"><div class="control-heading"><label for="${id}">${e(label)}</label><span class="value-unit"><input id="${id}" data-path="${e(path)}" data-number-sync type="number" value="${value ?? ""}" min="${min}" max="${max}" step="${inc}" aria-describedby="${id}-help">${e(unit)}</span></div><input type="range" data-range="${e(path)}" aria-label="${e(label)} slider" aria-describedby="${id}-help" min="${min}" max="${max}" step="${inc}" value="${value ?? min}" ${disabled ? "disabled" : ""}>${ends.length ? `<div class="range-ends"><span>${e(ends[0])}</span><span>${e(ends[1])}</span></div>` : ""}<p id="${id}-help">${e(help)}</p></div>`;
}
function select(path, label, options, help = "") {
  const id = boundId(path), value = get(path);
  return `<div class="field-stack"><label for="${id}">${e(label)}</label><select id="${id}" data-path="${e(path)}" data-select>${options.map(o => {const [v,t] = Array.isArray(o) ? o : [o,o];return `<option value="${e(JSON.stringify(v))}" ${JSON.stringify(value) === JSON.stringify(v) ? "selected" : ""}>${e(t)}</option>`;}).join("")}</select>${help ? `<small>${e(help)}</small>` : ""}</div>`;
}
function check(path, label, help = "") {
  return `<label class="check-row"><input type="checkbox" data-path="${e(path)}" ${get(path) ? "checked" : ""}><span>${e(label)}${help ? `<small>${e(help)}</small>` : ""}</span></label>`;
}
function button(action, text, cls="", attrs="") { return `<button type="button" data-action="${action}" class="${cls}" ${attrs}>${e(text)}</button>`; }
function next(target, text) { return `<div class="next-step">${button(`next:${target}`, text,"primary")}</div>`; }
function heading(title, intro) { return `<header class="section-goal"><h1>${e(title)}</h1><p class="intro">${e(intro)}</p></header>`; }
function video(c, opts = {}) {
  const encoded = encodeURIComponent(c.name);
  return `<div class="video ${opts.crop ? "crop-active" : ""}" data-video="${e(c.name)}"><img src="/api/stream.mjpg?camera=${encoded}" alt="Live view from ${e(c.name)}" data-stream><p class="video-empty">Waiting for an image. Connect this camera or choose another source.</p><span class="video-label">${e(c.name)} · ${e(labelForSource(c))}</span>${opts.overlay ? '<div id="tag-overlay" class="tag-overlay"></div>' : ""}</div>`;
}
function cameraEvidence({overlay=false,recognition=false} = {}) {
  const cam = camera();
  return `<section class="evidence ${recognition ? "recognition-evidence" : ""}" aria-label="Video and observed performance"><div class="toolbar"><select id="camera-select" aria-label="Camera">${cameras().map(c=>`<option value="${e(c.name)}" ${c.name===cam.name?"selected":""}>${e(c.name)}${c.enabled?"":" · disabled"}</option>`).join("")}</select>${button("all-cameras",allCameras ? "Selected camera" : `View all cameras (${cameras().filter(c=>c.enabled).length})`)}</div>${allCameras ? `<div class="camera-grid">${cameras().filter(c=>c.enabled).map(c=>`<button data-action="camera:${e(c.name)}" class="${c.name===selectedCamera?"selected":""}">${video(c)}<p class="camera-caption" data-camera-rate="${e(c.name)}"></p></button>`).join("")}</div>` : video(cam,{overlay,crop:cropMode})}<div class="video-footer"><span data-live="camera-error"></span><span>Preview limit ${fmt(cfg.web.preview_fps,0)} fps · independent of recognition</span></div><div class="live-strip"><span>Processed <strong data-live="processed-fps">—</strong> fps</span><span>Scene <strong data-live="scene-hz">—</strong> Hz</span><a href="#recognition">Recognition &amp; performance</a></div><p class="measurement-note" data-live="measurement-state"></p><p class="context-note" data-live="scene-coverage"></p><div data-live-detail="robot-rates"></div><p class="context-note" data-live="received-rate"></p><div data-live-detail="setting-comparison"></div>${recognition ? `<dl class="measurements"><dt>Analysis work per frame</dt><dd><span data-live="work-ms">—</span> ms</dd><dt>Recognition only</dt><dd><span data-live="recognition-ms">—</span> ms</dd><dt>Whole-image searches</dt><dd><span data-live="global-hz">—</span> Hz</dd><dt>Local decoding attempts</dt><dd><span data-live="local-hz">—</span> /s</dd><dt>Oldest robot observation</dt><dd><span data-live="oldest-age">—</span> ms</dd></dl><p class="context-note">A scene cycle includes a fresh observation of every enabled robot. Camera FPS, preview FPS and ROS publishing rate are different measurements.</p>` : ""}</section>`;
}
function cameraControls(compact=false) {
  const c = camera(), p = camPath();
  if (c.source.trim().toLowerCase() === "synthetic") return `<h2>Try the simulated camera</h2><p class="help">This checks the setup and processing flow. It cannot validate real exposure, lighting or motion blur.</p>${slider(`${p}.synthetic.px_per_m`,"Image detail",100,1000,10,"px/m","More pixels make small tags clearer and increase processing.",["Fewer pixels","More detail"])}${slider(`${p}.synthetic.noise_px`,"Image noise",0,10,.1,"levels","Add simulated image noise to see whether recognition still holds.")}${slider(`${p}.synthetic.perspective`,"Perspective",0,.3,.01,"","Changes the simulated viewing angle. Recheck the field transform afterwards.")}${select(`${p}.synthetic.view`,"Camera viewpoint",[["top","Above the field"],["oblique","Oblique view"]])}`;
  let out = `<h2>${compact ? "Camera settings" : "Balance detail and motion"}</h2><div class="field-row"><span>Requested image size</span><span class="dimensions"><input type="number" min="1" step="1" data-path="${p}.width" value="${c.width ?? ""}" aria-label="Image width"> × <input type="number" min="1" step="1" data-path="${p}.height" value="${c.height ?? ""}" aria-label="Image height"> px</span></div><p class="help">More pixels help smaller tags; they also increase bandwidth and processing. The device may deliver a different size.</p>${number(`${p}.fps`,"Requested frame rate","fps",{min:1,step:1,help:"A request to the camera, not a guarantee. Compare the processed rate beside the image."})}`;
  if (c.source.trim().toLowerCase() === "mobile") {
    const m = `${p}.mobile`;
    out += `<div class="control-section">${slider(`${m}.max_exposure_ms`,"Exposure limit",.1,1000,.1,"ms","A shorter limit reduces motion blur, but the phone may raise ISO and add noise. Actual exposure can be shorter.",["Less blur","More light"])}<label class="check-row"><input type="checkbox" data-auto-path="${m}.max_exposure_ms" ${c.mobile.max_exposure_ms===null?"checked":""}><span>Let the camera choose without an exposure limit</span></label>${select(`${m}.focus`,"Focus",[["auto","Automatic"],["infinity","Fixed at infinity"]],"Automatic focus adapts but can hunt. Fixed focus helps if the field stays sharp.")}${slider(`${m}.zoom`,"Zoom",1,10,.1,"×","Larger tags are easier to read; zooming also reduces the visible field. The lens can limit this setting.")}${slider(`${m}.jpeg_quality`,"Image transmission quality",30,100,1,"%","Higher preserves tag edges but sends more data. Lower quality can introduce compression artefacts.")}${number(`${m}.exposure_compensation`,"Brightness compensation","steps",{step:1,help:"Supported steps depend on the phone."})}${check(`${m}.torch`,"Keep the phone torch on")}</div>`;
  } else out += `<div class="control-section">${number(`${p}.exposure`,"Manual exposure","driver units",{help:"Leave empty for the device default. Exposure units depend on the camera driver; they are not necessarily milliseconds."})}${select(`${p}.autofocus`,"Autofocus",[[null,"Device default"],[true,"Automatic"],[false,"Fixed / off"]])}</div>`;
  return out;
}
function resolveSchema(s) { return s?.$ref ? schema.$defs[s.$ref.split("/").pop()] : s || {}; }
function schemaDefault(s) { s=resolveSchema(s); if(s.default!==undefined)return copy(s.default); if(s.anyOf)return schemaDefault(s.anyOf.find(x=>x.type!=="null")); if(s.enum)return s.enum[0]; if(s.type==="object")return Object.fromEntries(Object.entries(s.properties||{}).map(([k,v])=>[k,schemaDefault(v)])); if(s.type==="array")return []; if(s.type==="boolean")return false; return s.type==="string"?"":0; }
function schemaFields(value, spec, path, title="") {
  spec=resolveSchema(spec); const nullable=spec.anyOf?.some(s=>s.type==="null");
  if(spec.anyOf)spec={...resolveSchema(spec.anyOf.find(s=>s.type!=="null")),description:spec.description};
  if(spec.type==="object" && spec.properties) return `<fieldset class="schema-group">${title?`<legend>${e(title)}</legend>`:""}${Object.entries(spec.properties).map(([key,s])=>schemaFields(value?.[key],s,`${path}.${key}`,s.title||pretty(key))).join("")}</fieldset>`;
  if(spec.type==="array" && resolveSchema(spec.items).type==="object" && Array.isArray(value)) return `<fieldset class="schema-group"><legend>${e(title)}</legend>${value.map((v,i)=>`<div class="schema-array-item">${schemaFields(v,spec.items,`${path}.${i}`,`Item ${i+1}`)}${button(`remove-item:${path}:${i}`,"Remove this item","quiet")}</div>`).join("")}${button(`add-item:${path}`,"Add an item")}</fieldset>`;
  const id=boundId(path), help=spec.description||"";
  if(spec.enum)return select(path,title,[...(nullable?[[null,"Automatic / not set"]]:[]),...spec.enum],help);
  if(spec.type==="boolean")return nullable ? select(path,title,[[null,"Device default"],[true,"On"],[false,"Off"]],help) : check(path,title,help);
  if(spec.type==="number"||spec.type==="integer")return number(path,title,"",{min:spec.minimum,max:spec.maximum,step:spec.type==="integer"?1:"any",help:help+(nullable?" Leave empty for automatic / not set.":"")});
  if(spec.type==="object"||spec.type==="array")return `<div class="schema-field"><label for="${id}">${e(title)} (JSON)</label><textarea id="${id}" data-json-path="${e(path)}">${e(JSON.stringify(value,null,2))}</textarea><p>${e(help)}</p></div>`;
  return `<div class="schema-field"><label for="${id}">${e(title)}</label><input id="${id}" data-path="${e(path)}" data-string value="${e(value??"")}"><p>${e(help)}</p></div>`;
}
function fullSettings(path, spec, label) { return `<details><summary>${e(label)}</summary>${schemaFields(get(path),spec,path)}</details>`; }
function recognitionControls() {
  const d=cfg.detector, active=d.mode==="klt"||d.compare;
  return `<section class="control-section" id="recognition-method"><h2>Recognition method</h2>${select("detector.mode","Robot tags",[["detection","Detect every processed frame"],["klt","KLT with periodic identity checks"]],"Detection reads identities every frame. KLT follows image features between decoding passes.")}${check("detector.compare","Compare both methods on the same images","Adds processing load. Only the selected method controls the robots; interpret overall throughput with that extra cost in mind.")}${slider("detector.decimate","Detection downsampling",1,8,.1,"×","Lower keeps detail for small tags. Higher reduces the pixels analysed, but can miss tags.",["More detail","Less processing"])}</section><section class="control-section" id="local-tracking"><h2>Global search and local tracking</h2><p class="help">${active?"KLT is active. Errors or the identity-age limit can trigger decoding sooner.":"Detection searches every processed frame. The KLT settings below are kept for when you select KLT or enable comparison."}</p><fieldset ${active?"":"disabled"} style="border:0;padding:0;margin:20px 0 0;min-width:0">${slider("detector.klt.global_interval","Whole-image search interval",2,300,1,"frames","Search the whole processed image, including the current crop, for new or lost tags. Shorter intervals cost more CPU.")}<p class="interval-estimate" data-estimate="global_interval"></p>${slider("detector.klt.redetect_interval","Local identity check interval",1,300,1,"frames","Re-decode tags around their tracked position. Shorter intervals verify identities more frequently.")}<p class="interval-estimate" data-estimate="redetect_interval"></p>${slider("detector.klt.max_decode_age","Maximum time without decoding",.01,2,.01,"s","This time limit can force a check before the frame interval is reached.")}${slider("detector.klt.max_frame_gap","Maximum gap between images",.01,1,.01,"s","Reset optical flow after a longer pause; a longer limit accepts larger image changes.")}${slider("detector.klt.fb_error","Tracking consistency tolerance",.1,5,.1,"px","Lower rejects uncertain tracks sooner. Higher can retain less accurate tracks.")}${slider("detector.klt.min_points","Minimum consistent points",4,32,1,"points","More points require stronger tracking evidence, but can reject a small or partly hidden tag.")}</fieldset></section><section class="control-section" id="recognition-camera">${cameraControls(true)}</section><section class="control-section"><h2>All recognition options</h2>${select("detector.family","Printed tag family",["tag16h5","tag25h9","tag36h10","tag36h11"],"This must match the tags on the field and robots.")}${select("detector.backend","Decoder",[["opencv","OpenCV"],["pupil","Pupil AprilTags"],["auto","Automatic"]],"The actual backend is shown beside the image. An unavailable optional backend falls back to OpenCV.")}${select("detector.corner_refinement","Corner refinement",[["none","None"],["subpix","Subpixel"],["contour","Contour"],["apriltag","AprilTag"]],"Refinement can improve positions at an extra processing cost; availability depends on the decoder.")}${number("detector.min_marker_perimeter","Minimum relative tag perimeter","",{min:.001,step:.001,help:"Smaller values admit smaller candidates and increase the search workload."})}${fullSettings(camPath(),schema.properties.camera,"All settings for this camera")}</section>`;
}

function projectScreen() {
  const current = project ? `<h2>${e(project.name)}</h2><p class="help">This installation is saved locally. Resume any step; its live checks are always measured again.</p><div class="field-stack"><label for="project-name">Project name</label><input id="project-name" maxlength="120" value="${e(project.name)}"></div><div class="inline-actions">${button("rename-project","Rename")}${button(`step:${project.step||"field"}`,"Resume setup","primary")}<a class="button" href="/api/projects/${project.id}/export">Export project</a></div>` : `<h2>Create your first project</h2><p class="help">A project keeps the field, cameras, robots, calibrations and GAMA settings together.</p><div class="field-stack"><label for="project-name">Project name</label><input id="project-name" maxlength="120" placeholder="e.g. Workshop arena" autocomplete="off"></div><label class="check-row"><input type="checkbox" id="project-empty"><span>Start without the configured robots<small>Keep the current cameras, field and ROS settings. Add robots one at a time.</small></span></label><div class="inline-actions">${button("create-project","Create project","primary")}</div>`;
  return heading("Your installation, ready to return to.","Create a project or reopen a saved installation. You can leave setup and continue from any step.")+`<div class="workspace-grid equal"><section>${current}<p class="project-summary">Current configuration: ${cameras().filter(c=>c.enabled).length} camera(s), ${cfg.robots.length} robot(s), ${cfg.world.tags.length} field tags.</p>${project ? `<details><summary>Create another project</summary><div class="field-stack"><label for="new-project-name">New project name</label><input id="new-project-name" maxlength="120"></div>${button("copy-project","Save this installation as a new project")}</details>` : ""}<div class="control-section"><h2>Saved projects</h2>${projectList.length ? `<ul class="project-list">${projectList.map(p=>`<li><div><h3>${e(p.name)}</h3><p>${p.cameras} camera(s) · ${p.robots} robot(s) · ${e(new Date(p.updated_at*1000).toLocaleDateString())}</p></div><div class="links">${button(`load-project:${p.id}`,p.active?"Reload saved settings":"Open project")}<a href="/api/projects/${p.id}/export">Export</a></div></li>`).join("")}</ul>` : '<p class="empty">No saved project yet. The current configuration remains available while you create one.</p>'}<p class="help">Project export keeps settings, preparation and progress. Download recorded trial reports separately from Recognition.</p><label class="button" for="import-project">Import a project</label><input id="import-project" type="file" accept="application/json,.json" hidden></div></section><section>${video(camera())}<p class="context-note">${e(labelForSource(camera()))}. Performance feedback appears as soon as frames are processed.</p><dl class="measurements"><dt>Processed image rate</dt><dd><span data-live="processed-fps">—</span> fps</dd><dt>Fresh scene cycles</dt><dd><span data-live="scene-hz">—</span> Hz</dd></dl></section></div>`;
}
function sourceOptions(current) {
  const options = [["mobile","Phone camera"],["usb","USB camera"],["custom","Network stream or video file"],["synthetic","Simulation"]];
  return options.map(([kind,label])=>`<option value="${kind}" ${kind===current?"selected":""}>${label}</option>`).join("");
}
function sourceControls() {
  const c = camera(), path = camPath(), mobile = status?.mobile;
  const kind = ["mobile","synthetic"].includes(c.source) ? c.source : /^\d+$/.test(c.source) ? "usb" : "custom";
  const address = kind==="usb" ? "USB camera index" : "Stream URL or video file";
  return `<h2>Connect ${e(c.name)}</h2>
    <label class="field-stack">Source type<select id="source-kind">${sourceOptions(kind)}</select></label>
    ${["usb","custom"].includes(kind)?`<label class="field-stack">${address}
      <input id="source-value" data-path="${path}.source" data-string value="${e(c.source)}">
      <small>${kind==="usb"?"The first USB camera is usually 0. Use a different index for each camera.":"Enter the stream address or a file path on the middleware computer."}</small></label>`:""}
    ${kind==="mobile"?`<p>Open Tango Camera on the same Wi-Fi network. Select <strong>${e(c.name)}</strong> and enter the pairing code.</p>
      <p><strong data-live="pairing-code">${e(mobile?.pairing_code||"Waiting for pairing code")}</strong></p>
      <p class="help"><a href="https://github.com/projet-tango/tango-camera-mobile/releases" target="_blank" rel="noopener">Install Tango Camera for Android</a>
      ${mobile?.web?.length?` · <a href="${e(mobile.web[0])}" target="_blank" rel="noopener">Open browser camera</a>`:""}</p>`:""}
    ${path!=="camera"?check(path+".enabled","Use this camera in this project"):""}`;
}

function cameraScreen() {
  const framing = `<p class="help">Leave room for the field and robot movement. Recheck the four corners after changing framing.</p>
    <div class="inline-actions">${button("crop-field","Crop around field")}${button("draw-crop",cropMode?"Cancel drawing":"Draw crop")}${button("clear-crop","Use full image")}</div>
    ${select(camPath()+".rotate","Rotate image",[[0,"0°"],[90,"90°"],[180,"180°"],[270,"270°"]])}
    ${select(camPath()+".flip","Mirror image",[["none","No mirror"],["horizontal","Horizontal"],["vertical","Vertical"],["both","Both axes"]])}`;
  const adjustments = cameraSetupOpen ? `<div class="stage-grid camera-adjustment">
    <section>${simpleCamera({fps:true,crop:cropMode})}</section><section>
      <div class="tabs" role="tablist" aria-label="Camera adjustments">${[["image","Image"],["framing","Framing"],["all","All settings"]].map(([id,label])=>`<button role="tab" data-action="camera-tab:${id}" aria-selected="${cameraTab===id}">${label}</button>`).join("")}</div>
      ${cameraTab==="framing"?framing:cameraTab==="all"?schemaFields(camera(),schema.properties.camera,camPath()):cameraControls(true)}
      <div data-live-detail="setting-comparison"></div>
      <details><summary>Image quality measurements</summary><ul class="status-list" id="camera-checks"></ul></details>
    </section>
  </div>` : "";
  return heading("Reconstruct the field.", "Use the plan to check which corner tags the cameras read and whether they stay readable.")
    + `<div class="stage-grid"><section>${fieldPlan("placement")}</section><section>
      <h2>Check the four corners</h2><p class="help">Aim the cameras so the four tags stay in view across the installation. Adjust the angle, lighting or focus if a corner drops out.</p>
      <div id="placement-readings">${placementReadings()}</div>
      <p class="help">Readings cover the last four seconds of checks. A remembered field can remain on the plan while a tag is missing.</p>
      <div class="inline-actions">${button("show-camera-settings",cameraSetupOpen?"Hide camera adjustments":"Preview and adjust cameras")}</div>
    </section></div>${adjustments}` + next("robots","Continue to robots");
}

const cornerNames = ["Top left", "Top right", "Bottom right", "Bottom left"];
function fieldScreen() {
  const assignments = cornerNames.map((name,index)=>`<button type="button" data-action="choose-corner:${index}" class="corner-choice" aria-pressed="${corner===index}">
    <span>${e(name)}</span><strong>${cornerIds[index]==null?"Choose tag":"#"+cornerIds[index]}</strong></button>`).join("");
  const options = [...new Set([...(scan?.tags||[]).map(t=>t.id),...cfg.world.tags.map(t=>t.id)])]
    .filter(id=>!cfg.robots.some(r=>r.tag_id===id))
    .map(id=>`<option value="${id}" ${cornerIds[corner]===id?"selected":""}>#${id}</option>`).join("");
  return heading("Match tags to the GAMA corners.", "Choose a corner on the plan, then click its detected tag in the image. Repeat for all four corners.")
    + `<div class="stage-grid"><section>
      ${simpleCamera({overlay:true})}
      <div class="inline-actions">${button("scan-tags","Find visible tags")}
      <span class="help">${scan?.camera===selectedCamera?scan.tags.length+" tags found":"Switch views if another camera sees the tag."}</span></div>
    </section><section>
      <h2>Assign the four corners</h2>
      <div id="corner-map" class="corner-map" aria-label="GAMA field corners">${assignments}</div>
      <label class="field-stack">Tag for ${e(cornerNames[corner])}<select id="corner-tag-choice">
        <option value="">Choose a tag</option>${options}</select></label>
      <div class="field-row"><label for="field-width">Field width</label><span class="value-unit"><input id="field-width" type="number" min=".05" step=".01" value="${fieldWidth}"> m</span></div>
      <div class="field-row"><label for="field-height">Field height</label><span class="value-unit"><input id="field-height" type="number" min=".05" step=".01" value="${fieldHeight}"> m</span></div>
      <p class="help">Measure between the centres of the printed tags.</p>
      <div class="inline-actions">${button("assign-field","Apply assignments","primary")}</div>
      <p data-live="field-status" class="help"></p>
      <details><summary>Estimate dimensions or edit field settings</summary>
        ${number("world.tag_size","Printed tag size","m",{min:.001,step:.001,help:"Measure the black square, excluding its white margin."})}
        ${button("propose-field","Estimate from this image")}${fullSettings("world",schema.properties.world,"All field settings")}
      </details>
    </section></div>` + next("camera","Check camera placement");
}

function robotPreparation(r) {
  const saved=(project?project.preparation?.[r.name]:preparationDraft[r.name])||{}, domain=status?.ros_domain_id??0;
  const distro=saved.distro||status?.host?.ros_distro||"jazzy", container=saved.container||"";
  const q=s=>`'${String(s).replaceAll("'","'\\''")}'`;
  const script=`source /opt/ros/${/^[a-z0-9_]+$/.test(distro)?distro:"jazzy"}/setup.bash\nexport ROS_DOMAIN_ID=${domain}\npython3 ${container?"/tmp/":""}alphabot2_wheels.py --ros-args -r __ns:=/${r.name}`;
  const commands=container?`docker start ${q(container)}\ndocker cp alphabot2_wheels.py ${q(container+":/tmp/alphabot2_wheels.py")}\ndocker exec -it -e ROS_DOMAIN_ID=${domain} ${q(container)} bash\n\n# Inside the container:\n${script}`:script;
  return `<h2>Prepare ${e(r.name)}</h2><p class="help">A visible tag does not mean that its motor driver is listening. Prepare the robot first, then verify those two connections separately.</p><div class="field-stack"><label for="robot-family">Robot preparation</label><select id="robot-family" data-prep="family"><option value="alphabot" ${saved.family!=="other"?"selected":""}>AlphaBot2 · Raspberry Pi</option><option value="other" ${saved.family==="other"?"selected":""}>Another ROS robot</option></select></div>${saved.family==="other"?`<p class="help">Start your driver in namespace <strong>/${e(r.name)}</strong> on ROS domain <strong>${domain}</strong>. It should listen to wheels, cmd_vel or the configured command topic. Discovery shows what it actually listens to.</p>`:`<ol><li>Download the existing wheels driver and put it on the Raspberry Pi.</li><li>Use the same ROS domain as this middleware.</li><li>Start the driver natively or inside your existing ROS container.</li></ol><a class="button" href="/static/alphabot2_wheels.py" download>Download AlphaBot wheels driver</a><div class="field-row"><label for="prep-distro">Robot ROS distribution</label><input id="prep-distro" data-prep="distro" value="${e(distro)}" pattern="[a-z0-9_]+"></div><div class="field-stack"><label for="prep-container">Existing Docker container name (optional)</label><input id="prep-container" data-prep="container" value="${e(container)}"><small>Leave empty for native ROS. Docker commands assume an existing ROS container with GPIO access already configured.</small></div><pre id="driver-command">${e(commands)}</pre><p class="help">Run these commands on the robot. The driver reads wheel commands in its namespace; GPIO access must be available there.</p>`}<ul class="prep-checklist">${[["powered","Robot powered and connected to the same network"],["driver","Driver installed and started"],["tag","AprilTag attached, FRONT arrow facing forward"]].map(([key,text])=>`<li><label><input type="checkbox" data-prep="${key}" ${saved[key]?"checked":""}>${text}</label></li>`).join("")}</ul><p class="help">These checkboxes record your preparation. The live checks below verify what the middleware can actually see.</p>`;
}
function robotScreen() {
  const robot = cfg.robots.find(r=>r.name===selectedRobot);
  const domain = status.ros_domain_id??0;
  const picker = cfg.robots.length ? `<label class="field-stack">Robot<select id="setup-robot-select">${cfg.robots.map(r=>`<option value="${e(r.name)}" ${r.name===selectedRobot?"selected":""}>${e(r.name)}</option>`).join("")}</select></label>` : "";
  const add = `<div id="discovered-robots"></div><div class="inline-actions">${button("refresh-discovery","Find ROS robots")}${button("scan-new-tags","Read robot tags")}</div>
    <div class="inline-actions">${robotTagCandidates.filter(t=>!cfg.robots.some(r=>r.tag_id===t.id)).map(t=>button("add-tag:"+t.id,"Add tag #"+t.id)).join("")}</div>
    <label class="field-stack">ROS robot name<input id="new-robot-name" placeholder="robot1" pattern="[A-Za-z][A-Za-z0-9_]*"></label>
    <label class="field-stack">AprilTag ID<input id="new-robot-tag" type="number" min="0" step="1" value="${Math.max(9,...cfg.robots.map(r=>r.tag_id))+1}"></label>
    ${button("add-robot","Add robot","primary")}`;
  const robotIndex = cfg.robots.indexOf(robot);
  const prepared = robot ? (project?.preparation||preparationDraft)[robot.name]||{} : {};
  const tasks = robot ? `<ol class="robot-checklist">
      <li><h2>Connect the driver and read its tag</h2>
        <p class="help">On the robot, start ROS 2 on domain <strong>${domain}</strong>. Start the wheels script in <strong>/${e(robot.name)}</strong> or run the configured driver. Attach tag <strong>#${robot.tag_id}</strong> facing forward.</p>
        <ul class="corner-readings">
          <li><span>ROS driver</span><strong data-live="robot-driver"></strong></li>
          <li><span>AprilTag</span><strong data-live="robot-tag"></strong></li>
          <li><span>Position on the field</span><strong data-live="robot-visible"></strong></li>
        </ul>
        <details><summary>AlphaBot, Docker and tag assignment</summary>${robotPreparation(robot)}
          <p><a href="/print/tags?which=custom&amp;ids=${robot.tag_id}&amp;robot_size_mm=80" target="_blank" rel="noopener">Print tag #${robot.tag_id}</a></p>
          ${button("scan-robot-tags","Read a replacement tag")}
          <div class="inline-actions">${robotTagCandidates.map(t=>button("use-robot-tag:"+t.id,"Use tag #"+t.id)).join("")}</div>
          ${button("identify-robot","Identify by a short movement")}
        </details>
      </li>
      <li><h2>Check that it moves as commanded</h2>
        <p class="help">Leave space around the robot. Check a short forward movement and a turn. Calibrate if the direction or speed is wrong.</p>
        <div class="inline-actions">${button("check-robot","Run motion check")}${button("calibrate-robot","Calibrate")}${button("cancel-robot-job","Stop procedure")}</div>
        <p class="help" data-live="robot-job"></p><p class="help" data-live="robot-calibrated"></p>
        <label class="check-row"><input type="checkbox" data-prep="motion_checked" ${prepared.motion_checked?"checked":""}><span>I saw this robot move forward and turn as commanded.</span></label>
      </li>
      <li><h2>Check tracking across the field</h2>
        <p class="help">Start recording, then move the robot through all nine areas, including edges. Carry it by hand or use Manual movement. Watch for unvisited areas and tracking interruptions.</p>
        <div class="field-row"><label for="coverage-duration">Recording duration</label><span class="value-unit"><input type="number" id="coverage-duration" min="5" max="120" step="1" value="45"> s</span></div>
        <div class="inline-actions">${button("start-coverage","Record coverage","primary")}${button("cancel-trial","Cancel recording","",'id="stop-coverage"')}</div>
      </li>
    </ol>
    <details><summary>Change robot settings</summary>${schemaFields(robot,schema.$defs.RobotConfig,"robots."+robotIndex)}</details>
    <details><summary>Add another robot</summary>${add}</details>` : `<h2>Add the first robot</h2>
    <p class="help">Start its driver on ROS domain ${domain}. Find it on ROS or enter its name and printed tag ID.</p>${add}`;
  return heading("Verify each robot on the field.", "Connect its driver, check its movement, then record how well it stays visible across the track.")
    + `<div class="stage-grid"><section id="robot-monitor">${fieldPlan("robots")}
      ${robot?`<div id="robot-coverage-result">${coverageResult()}</div>${manualControls()}`:""}
      <p class="help">Need driver setup? <a href="https://projet-tango.github.io/tango-middleware/software.html" target="_blank" rel="noopener">Read the robot and ROS guide</a>.</p>
    </section><section>${picker}${tasks}</section></div>` + next("gama","Continue to GAMA");
}

function manualControls() {
  return `<section class="manual-motion"><h2>Manual movement</h2>
    <p class="help">Press and hold to move. Release to stop. Pause GAMA first and keep the path clear.</p>
    <div class="drive-actions">
      <button type="button" data-drive="left">Turn left</button>
      <button type="button" data-drive="forward">Forward</button>
      <button type="button" data-drive="right">Turn right</button>
      <button type="button" data-drive="reverse">Reverse</button>
    </div>
    <div class="field-row"><label for="drive-speed">Travel speed</label><span class="value-unit"><input id="drive-speed" type="number" min=".02" max=".3" step=".01" value=".08"> m/s</span></div>
    <p class="help" data-live="manual-readiness"></p></section>`;
}

function gamaScreen() {
  const domain=status?.ros_domain_id??0;
  return heading("Connect the simulation to this installation.","GAMA and the robot drivers must use the same ROS domain. Match the robot names and coordinate frame before starting the model.")+`<div class="workspace-grid">${cameraEvidence()}<section><h2>Use these values in GAMA</h2><dl class="measurements"><dt>ROS domain</dt><dd>${domain}</dd><dt>Robot names</dt><dd>${e(cfg.robots.map(r=>r.name).join(", ")||"No robot configured")}</dd><dt>ROS namespace</dt><dd>${e(cfg.ros.namespace)}</dd></dl><p class="help">Set the domain in the GAMA model parameters. The GAMA ROS plugin does not inherit ROS_DOMAIN_ID automatically.</p><ul class="status-list"><li><span>GAMA connection</span><span class="state" data-live="gama-state"></span></li><li><span>Last request</span><span class="state" data-live="gama-age"></span></li><li><span>Middleware bus</span><span class="state" data-live="bus-kind"></span></li></ul>${select("ros.bus","Control connection",[["auto","Automatic"],["ros2","ROS 2 · physical robots"],["loopback","Loopback · virtual robots"]],"Automatic uses ROS 2 when available. A simulated camera alone does not disconnect physical robot commands.")}${number("ros.domain_id","Middleware ROS domain","",{min:0,max:232,step:1,help:"Empty uses ROS_DOMAIN_ID from the environment. Changing the value restarts the middleware bus."})}<div class="control-section"><h2>GAMA coordinate frame</h2>${number("logical.width","World width","GAMA units",{min:.001,step:"any"})}${number("logical.height","World height","GAMA units",{min:.001,step:"any"})}${select("logical.origin","Origin",[["top_left","Top left · y down"],["bottom_left","Bottom left · y up"]])}${select("logical.heading_unit","Heading unit",[["deg","Degrees"],["rad","Radians"]])}${fullSettings("logical",schema.properties.logical,"All frame mapping options")}${fullSettings("ros",schema.properties.ros,"All ROS topics, rates and discovery settings")}</div></section></div>`+next("recognition","Keep connection & tune recognition");
}
function trialControls() {
  const targets=cfg.robots.filter(r=>r.enabled&&r.tag_id>=0);
  return `<section class="control-section" id="motion-trial"><h2>Test these settings in motion</h2><ol class="trial-protocol"><li><strong>Still:</strong> keep the tag still and record a stationary trial to measure position spread.</li><li><strong>Moving:</strong> move it across the field, including the edges, at a representative speed. Record losses and interruptions.</li><li><strong>Compare:</strong> repeat the same action after a setting change; compare the saved reports. Enable parallel comparison to evaluate detection and KLT on the same images.</li></ol><p class="help">Record real observations, interruptions and processing time. A stationary trial measures position spread; a motion trial records losses and actual speed. Use a tag assigned in the Robots step; hand-held and stationary trials do not need a driver.</p><div class="field-stack"><label for="trial-tag">AprilTag ID</label><input id="trial-tag" type="number" min="0" step="1" value="${targets.find(r=>r.name===selectedRobot)?.tag_id??targets[0]?.tag_id??10}"></div><div class="field-stack"><label for="trial-motion">Test action</label><select id="trial-motion"><option value="manual">Move the tag by hand / observe the running model</option><option value="stationary">Keep the tag still</option><option value="robot">Drive a calibrated robot on a short repeated path</option></select></div><div class="field-row"><label for="trial-speed">Target travel speed</label><span class="value-unit"><input id="trial-speed" type="number" min="0.02" max="2" step="0.01" value="0.15"> m/s</span></div><p class="help">Used as a travel-speed ceiling for controlled robot motion. Hand motion is measured, not controlled. The recorded speed can be lower during turns, near the ends or while waiting for another robot.</p><div class="field-row"><label for="trial-duration">Recording duration</label><span class="value-unit"><input id="trial-duration" type="number" min="2" max="120" step="1" value="20"> s</span></div><div class="inline-actions">${button("start-trial","Start recording","primary")}${button("cancel-trial","Stop recording")}</div><p class="help">Changing camera, recognition or installation settings interrupts the recording and marks its result. A synthetic run is labelled and cannot validate real optical robustness.</p><div id="trial-results" aria-live="polite"></div><details><summary>Previous trials in this project</summary><div id="trial-history"></div></details></section>`;
}
function recognitionScreen() {
  return heading("Balance refresh rate and reliable tracking.","Adjust recognition and the camera together. Measure the change, test movement, then keep the settings that work for this installation.")+`<div class="section-nav"><a href="#recognition-method">Recognition</a><a href="#local-tracking">Global & local tracking</a><a href="#recognition-camera">Camera</a><a href="#motion-trial">Motion trial</a></div><div class="workspace-grid">${cameraEvidence({recognition:true})}<section class="work-controls">${recognitionControls()}${trialControls()}</section></div>`+next("run","Keep settings & open control view");
}
function drivingScreen() {
  return heading("Your installation, live.","Watch the field and its robots. If a check needs attention, return directly to its setup step.")+`<div class="workspace-grid">${cameraEvidence({recognition:true})}<section><h2>Installation checks</h2><ul class="status-list"><li><span>Field located</span><a href="#field" class="state" data-live="field-status"></a></li><li><span>GAMA connection</span><a href="#gama" class="state" data-live="gama-state"></a></li><li><span>Image quality</span><a href="#camera" class="state" data-live="quality-state"></a></li><li><span>Robot observations</span><a href="#recognition" class="state" data-live="robot-count"></a></li></ul><h2>Robots</h2><div id="run-robots"></div><div class="inline-actions">${button("place-robots","Send robots to saved start positions")}</div><p class="help">GAMA requests drive the robots when it runs. Stop all robots remains available at the top of every screen.</p><div class="control-section"><h2>Selected robot</h2><select id="run-robot-select" aria-label="Selected robot">${cfg.robots.map(r=>`<option ${r.name===selectedRobot?"selected":""}>${e(r.name)}</option>`).join("")}</select><div class="inline-actions">${button("home-here","Set its start position here")}${button("stop-one","Stop this robot")}</div><div class="field-row"><label for="drive-speed">Manual forward speed</label><span class="value-unit"><input id="drive-speed" type="number" value="0.1" min="0" max="0.5" step="0.01"> m/s</span></div><div class="drive-actions"><button id="drive-hold" type="button">Hold to move forward</button></div><p class="help">Release to stop. Movement also stops when the page loses focus.</p></div></section></div>`;
}
function render() {
  if(!cfg||!status)return;
  stopDrive();
  if(!cameras().some(c=>c.name===selectedCamera))selectedCamera=cfg.camera.name;
  if(!cfg.robots.some(r=>r.name===selectedRobot))selectedRobot=cfg.robots[0]?.name;
  $("#project-switch").textContent=project?.name||"Current installation · create project";
  $("#steps").hidden=step==="project"||step==="run";
  $("#steps").innerHTML=steps.map(([id,label],i)=>`<button data-step="${id}" ${step===id?'aria-current="step"':""}><span class="step-number">${i+1}</span>${label}</button>`).join("");
  const activeStep = $('#steps [aria-current="step"]');
  if (activeStep && !$("#steps").hidden) {
    const nav = $("#steps");
    const item = activeStep.getBoundingClientRect(), visible = nav.getBoundingClientRect();
    nav.scrollLeft += item.left + item.width/2 - visible.left - visible.width/2;
  }
  const screens={project:welcomeScreen,sources:sourcesScreen,tags:tagsScreen,field:fieldScreen,camera:cameraScreen,robots:robotScreen,gama:gamaScreen,recognition:recognitionScreen,run:runScreen};
  // Removing a live MJPEG image alone can leave its HTTP connection open.
  // Abort old streams before replacing the screen, keeping API requests free.
  $$('[data-stream]').forEach(img=>{img.src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";});
  const needsVideo=["tags","field","camera"].includes(step)&&!status.cameras?.some(c=>c.processed_size&&!c.performance?.stale);
  $("#workspace").innerHTML=needsVideo?heading("Connect a video source first.","This step needs a recent camera image. Your saved settings stay available while the source reconnects.")+button("step:sources","Connect video","primary"):(screens[step]||welcomeScreen)();
  const goal = $("#workspace > .section-goal");
  const firstColumn = $("#workspace > :is(.stage-grid, .workspace-grid, .start-layout, .installation-layout) > :first-child");
  if (goal && firstColumn) {
    const sectionNav = $("#workspace > .section-nav");
    if (sectionNav) firstColumn.prepend(sectionNav);
    firstColumn.prepend(goal);
  }
  $$('[data-stream]').forEach(img=>{
    img.addEventListener("load",()=>{img.dataset.ready="true";renderTagOverlay();});
    img.addEventListener("error",()=>img.dataset.ready="false");
  });
  attachCrop(); attachDrive(); updateLive(); renderTagOverlay(); renderTrials(); updateChanges();
}

function updateLive() {
  if(!status||!cfg)return;
  for (const fieldView of $$('[data-field-view]')) fieldView.innerHTML = fieldSVG(fieldView.dataset.fieldView);
  const reads = $("#placement-readings");
  if (reads) reads.innerHTML = placementReadings();
  const coverage = $("#robot-coverage-result");
  if (coverage) coverage.innerHTML = coverageResult();
  const checklist = $("#installation-checklist");
  if (checklist) {
    const updated = installationChecklist();
    if (updated!==checklist.innerHTML && !checklist.contains(document.activeElement)) checklist.innerHTML = updated;
  }
  const coverageStart = $('[data-action="start-coverage"]'), coverageEnd = $("#stop-coverage");
  if (coverageStart) coverageStart.disabled = trialData.current?.status==="recording";
  if (coverageEnd) coverageEnd.disabled = trialData.current?.status!=="recording"||trialData.current?.protocol?.motion!=="coverage";
  const c=camStatus(), perf=c?.performance, pipe=c?.vision?.pipelines?.[cfg.detector.mode];
  const r=cfg.robots.find(r=>r.name===selectedRobot), obs=status.world?.robots?.[selectedRobot];
  const presence=status.presence?.[selectedRobot];
  const gama=status.gama?.last_request_age;
  const quality=status.checks?.overall;
  const changing=!!sending||!!pending.size, settled=perf&&!perf.stale&&!perf.settling&&!changing;
  const rates=Object.entries(status.performance?.robots||{});
  const covered=rates.filter(([,r])=>r.age_ms!==null&&r.age_ms<1000).length;
  const vals={
    "source-rate":hasLiveVideo(selectedCamera)?`${fmt(perf?.processed_fps)} fps processed`:c?.error||"Waiting for video",
    "pairing-code":status.mobile?.pairing_code||"Waiting for pairing code",
    "manual-readiness":manualMovementProblem()||"Ready for manual movement.",
    "processed-fps":fmt(perf?.processed_fps), "scene-hz":fmt(status.performance?.scene_hz),
    "work-ms":fmt(perf?.work_mean_ms),"recognition-ms":fmt(pipe?.mean_ms),
    "global-hz":fmt(perf?.global_search_hz),"local-hz":fmt(perf?.local_attempts_hz),
    "oldest-age":fmt(status.performance?.oldest_age_ms,0),
    "measurement-state":changing?"Applying settings… waiting for new measurements.":perf?.stale?"No recent processed frame. Connect this source to measure its rate.":perf?.settling?"Measuring the new settings… rates settle over a few seconds.":`Observed over ${fmt(perf?.window_s)} s · ${perf?.samples||0} processed frames · actual decoder ${c?.detector_backend||"starting"}`,
    "scene-coverage":`Scene coverage: ${covered}/${rates.length} enabled robots observed in the last second. One cycle requires a fresh observation of every enabled robot.`,
    "received-rate":c?.info?.backend==="mobile"?`Received from phone: ${fmt(c.info.received_fps)} fps · measured at the receiver before recognition${c.info.received_fps==null?"; waiting for recent frames":""}.`:"Received frame rate: unavailable independently for this source. Processed FPS includes source waiting and decoding.",
    "camera-error":c?.error||(!camera().enabled?"This camera is disabled.":"Live source; inspect the image as you adjust."),
    "field-status":status.world?.valid?`Located · ${status.world.world_tags_visible?.length||0} field tag(s) currently observed`:"Not located yet",
    "robot-visible":obs?.visible&&obs.age<.5?"Located":"Waiting for a position",
    "robot-tag":status.cameras?.some(cam=>hasLiveVideo(cam.name)&&cam.tags_visible?.includes(r?.tag_id))
      ? `#${r.tag_id} detected` : "Waiting for tag",
    "robot-driver":status.bus?.kind==="loopback"?"Loopback bus · no physical ROS check":presence?.known?(presence.online?"Driver listening":"No command subscriber"):"Not known yet",
    "robot-calibrated":r?.calibration?.calibrated_at?"Saved":"Not calibrated yet",
    "gama-state":gama!==null&&gama!==undefined&&gama<2?"Requests arriving":status.gama?.publishers_on_requests>0?"Connected, no recent request":"No request publisher found",
    "gama-age":gama===null||gama===undefined?"No request yet":`${fmt(gama)} s ago`,
    "bus-kind":status.bus?.kind==="loopback"?"Loopback · local simulation":status.bus?.kind||"Unknown",
    "quality-state":quality==="ok"?"Checks pass":quality==="bad"?"Needs adjustment":quality==="warn"?"Check the image":"Measuring…",
    "robot-count":`${Object.values(status.world?.robots||{}).filter(r=>r.visible).length} / ${cfg.robots.filter(r=>r.enabled).length} observed`,
    "mobile-state":status.mobile?.error|| (status.mobile?.client?"Phone connected.":"Waiting for a phone on the same network.")
  };
  const job=status.control?.robots?.[selectedRobot]?.calibration_job;
  vals["robot-job"]=job?`${pretty(job.procedure||"Procedure")}: ${job.status} · ${job.phase||""}${job.error?` · ${job.error}`:""}`:"No procedure running.";
  $$('[data-live]').forEach(el=>{const key=el.dataset.live;if(key in vals&&el.textContent!==vals[key])el.textContent=vals[key];});
  for (const entry of $$('[data-source-status]')) {
    const name = entry.dataset.sourceStatus;
    const source = cameras().find(c=>c.name===name);
    entry.textContent = !source?.enabled ? "Disabled" : hasLiveVideo(name)
      ? `${fmt(camStatus(name).performance.processed_fps)} fps` : "Waiting for video";
  }
  for (const drive of $$('[data-drive]')) drive.disabled = !!manualMovementProblem();
  $$('[data-camera-rate]').forEach(el=>{const s=camStatus(el.dataset.cameraRate);el.textContent=`${el.dataset.cameraRate} · ${fmt(s?.performance?.processed_fps)} processed fps${s?.error?` · ${s.error}`:""}`;});
  const rateBox=$('[data-live-detail="robot-rates"]');
  if(rateBox){const html=rates.length?`<details><summary>Fresh positions per robot · ${covered}/${rates.length} recent</summary><dl class="measurements">${rates.map(([name,r])=>`<dt>${e(name)}</dt><dd>${fmt(r.fresh_hz)} Hz · ${r.age_ms==null?"never observed":`${fmt(r.age_ms,0)} ms old`}</dd>`).join("")}</dl></details>`:'<p class="context-note">Add an enabled robot to measure scene refresh.</p>'; if(rateBox.innerHTML!==html){const open=rateBox.querySelector('details')?.open;rateBox.innerHTML=html;if(open)rateBox.querySelector('details').open=true;}}
  const comparison=$('[data-live-detail="setting-comparison"]');
  if(comparison){
    const before=measurementBaseline?.status?.cameras?.find(c=>c.name===selectedCamera)?.performance;
    const validBefore=before&&!before.stale&&!before.settling;
    const metric=(p,valid,key,unit)=>valid?`${fmt(p?.[key])} ${unit}`:"Not yet measured";
    const html=dirty()&&measurementBaseline?`<div class="setting-comparison"><h3>Before / current · ${e(selectedCamera)}</h3><p class="help">Before is the settled measurement captured when you first changed a setting. Current updates live; these are observations, not a controlled trial.</p><div class="table-wrap"><table class="trial-table"><thead><tr><th>Measurement</th><th>Before</th><th>Current</th></tr></thead><tbody><tr><td>Processed rate</td><td>${metric(before,validBefore,"processed_fps","fps")}</td><td>${metric(perf,settled,"processed_fps","fps")}</td></tr><tr><td>Analysis work</td><td>${metric(before,validBefore,"work_mean_ms","ms")}</td><td>${metric(perf,settled,"work_mean_ms","ms")}</td></tr></tbody></table></div><details><summary>Changed values (${touched.size})</summary><ul class="changed-values">${[...touched].map(([path,old])=>`<li>${e(pretty(path.replaceAll("."," / ")))}: ${e(JSON.stringify(old))} → ${e(JSON.stringify(get(path)))}</li>`).join("")}</ul></details></div>`:"";
    if(comparison.innerHTML!==html){const open=comparison.querySelector('details')?.open;comparison.innerHTML=html;if(open&&comparison.querySelector('details'))comparison.querySelector('details').open=true;}
  }
  $$('[data-estimate]').forEach(el=>{
    const key=el.dataset.estimate, frames=cfg.detector.klt[key];
    el.textContent=cfg.detector.mode!=="klt"&&!cfg.detector.compare?"Select KLT or comparison to use this interval.":!settled||!perf.processed_fps?"Timing estimate: waiting for settled processed throughput…":`Estimated nominal interval: ${fmt(frames/perf.processed_fps*1000,0)} ms · ${fmt(perf.processed_fps/frames,2)} Hz at ${fmt(perf.processed_fps)} processed fps. ${key==="global_interval"?"Resetting after an image gap triggers a whole-image search.":`Tracking failures and the ${fmt(cfg.detector.klt.max_decode_age,2)} s decoding-age limit can trigger an earlier local check.`}`;
  });
  const stopped=!!status.control?.estop;
  $("#stop-all").setAttribute("aria-pressed",String(stopped));
  $("#stop-all").textContent=stopped?"Robots stopped":"Stop all robots";
  $("#stop-all").disabled=stopped;
  $("#release-stop").hidden=!stopped;
  const discovery=$("#discovered-robots");
  if(discovery){const found=(status.discovery?.robots||[]).filter(r=>!cfg.robots.some(c=>c.name===r.name));const html=found.map(r=>`<div class="discovery-row"><p><strong>${e(r.name)}</strong><br>Found on ROS</p>${button(`adopt:${r.name}`,"Add this robot")}</div>`).join("");if(discovery.innerHTML!==html)discovery.innerHTML=html;}
  const robots=$("#run-robots");
  if(robots){const html=cfg.robots.map(r=>{const o=status.world?.robots?.[r.name],ctrl=status.control?.robots?.[r.name];return `<div class="robot-row"><div><strong>${e(r.name)}</strong><p>Tag #${r.tag_id} · ${o?.visible?"observed":"not observed"}</p><p>${e(ctrl?.status||"Waiting")}</p></div>${button(`robot:${r.name}`,"Inspect")}</div>`;}).join("")||'<p class="empty">No robots configured. Add them in the Robots step.</p>';if(robots.innerHTML!==html)robots.innerHTML=html;}
  const start=$('[data-action="start-trial"]'),cancel=$("#motion-trial [data-action='cancel-trial']");
  if(start)start.disabled=trialData.current?.status==="recording";
  if(cancel)cancel.disabled=trialData.current?.status!=="recording";
  const qualityBox=$("#camera-checks");
  if(qualityBox){const html=(c?.checks?.checks||[]).map(x=>`<li><div><strong>${e(x.label)}</strong>${x.advice?`<p class="help">${e(x.advice)}</p>`:""}</div><span class="state ${e(x.status)}">${e(x.value)}</span></li>`).join("")||'<li>Measurements appear when this camera sees tags.</li>';if(qualityBox.innerHTML!==html)qualityBox.innerHTML=html;}
}
function trialTable(summary) {
  if (summary?.coverage) return coverageTable(summary.coverage);
  const pipelines=Object.entries(summary?.pipelines||{});
  if(!pipelines.length)return '<p class="help">Waiting for a processed frame from the selected camera.</p>';
  return `<div class="table-wrap"><table class="trial-table"><thead><tr><th>Method</th><th>Observed</th><th>Losses</th><th>Longest gap</th><th>Mean / p95</th></tr></thead><tbody>${pipelines.map(([mode,s])=>`<tr><td>${mode==="klt"?"KLT":"Detection"}</td><td>${fmt((1-(s.missed_fraction??1))*100)}%</td><td>${s.losses}</td><td>${fmt(s.longest_interruption_ms,0)} ms</td><td>${fmt(s.mean_ms)} / ${fmt(s.p95_ms)} ms</td></tr>`).join("")}</tbody></table></div><p class="help">Camera-estimated mean speed: ${fmt(summary.measured_speed_mean_m_s,3)} m/s · longest gap between processed frames: ${fmt(summary.longest_frame_gap_ms,0)} ms.</p>${pipelines.some(([,s])=>s.stationary_spread_px!==null)?`<p class="help">Stationary position spread: ${pipelines.map(([m,s])=>`${e(m)} ${fmt(s.stationary_spread_px,2)} px`).join(" · ")}. This measures spread, not absolute accuracy.</p>`:""}`;
}
function renderTrials() {
  const current=$("#trial-results"),history=$("#trial-history"), t=trialData.current;
  if(current){const html=t?`<h3>${t.status==="recording"?`Recording · ${fmt(t.elapsed)} / ${t.protocol.duration} s`:`${pretty(t.status)} · ${e(t.reason||"")}`}${t.synthetic?" · simulation":""}</h3>${trialTable(t.summary)}${t.truncated?'<p class="error-inline">Raw samples reached their storage limit; the report is marked as truncated.</p>':""}${t.save_error?`<p class="error-inline">The report could not be saved: ${e(t.save_error)}</p>`:""}`:'<p class="empty">No trial recorded yet. A loss is a transition from observed to absent in processed images. Retained old positions are not counted as fresh observations.</p>';if(current.innerHTML!==html)current.innerHTML=html;}
  if(history){const html=trialData.trials.map(t=>`<article class="history-item"><h3>${e(new Date(t.started_at*1000).toLocaleString())}${t.synthetic?" · simulation":""}</h3><p>Tag #${t.protocol.tag_id} · ${e(t.protocol.camera)} · ${e(t.protocol.motion)} · ${fmt(t.elapsed)} s · ${e(t.status)}</p>${t.settings?`<p>Saved settings: ${e(t.settings.detector.mode)} · downsampling ${fmt(t.settings.detector.decimate)}× · global every ${t.settings.detector.klt.global_interval} frames · local every ${t.settings.detector.klt.redetect_interval} frames.</p>`:""}${trialTable(t.summary)}<a href="/api/vision/trials/${t.id}">Download settings, observations and result</a></article>`).join("")||'<p class="empty">Recorded trials will stay with this installation and can be downloaded for comparison.</p>';if(history.innerHTML!==html)history.innerHTML=html;}
}
function renderTagOverlay() {
  const layer=$("#tag-overlay"),img=$('[data-stream]');if(!layer||!img||!scan||scan.camera!==selectedCamera)return;
  const rect=img.getBoundingClientRect(), size=scan.preview_size||scan.image_size;
  if(!size?.[0]||!rect.width)return;
  const scale=Math.min(rect.width/size[0],rect.height/size[1]), x0=(rect.width-size[0]*scale)/2,y0=(rect.height-size[1]*scale)/2;
  const off=scan.crop_offset||[0,0];
  layer.innerHTML=scan.tags.filter(t=>t.role!=="robot").map(t=>`<button class="tag-point ${cornerIds.includes(t.id)?"assigned":""}" style="left:${x0+(t.u-off[0])*scale}px;top:${y0+(t.v-off[1])*scale}px" data-action="field-tag:${t.id}" aria-label="Assign tag ${t.id} to ${e(cornerNames[corner])}">#${t.id}</button>`).join("");
}
async function refreshProject() {
  const data=await api("GET","/api/projects");projectList=data.projects;
  project=data.active_id?await api("GET",`/api/projects/${data.active_id}`):null;
}
async function refreshConfig() { cfg=await api("GET","/api/config");lastCfgAt=Date.now(); }
async function go(target, persist=true) {
  if(!steps.some(([id])=>id===target))return;
  stopDrive();cropMode=false;step=target;if(step==="camera"&&!camStatus()?.processed_size)cameraTab="connect";render();window.scrollTo(0,0);$("#workspace").focus({preventScroll:true});
  if(target==="field") void scanFieldView().catch(err=>message(err.message,true));
  if(persist&&target!=="run"&&target!=="project"&&project&&project.step!==target){project=await api("PATCH",`/api/projects/${project.id}`,{step:target});}
}
async function changedExternally() {
  await refreshConfig();
  touched.clear(); measurementBaseline=null; pending.clear(); applyError=null;
  await refreshProject();
  [status,trialData] = await Promise.all([api("GET","/api/status"),api("GET","/api/vision/trials")]);
  readFieldAssignments();
  render();
}
async function robotAction(action,body={}) {
  if(!selectedRobot)throw new Error("Add a robot first.");
  await flush();
  if(dirty())throw new Error("Keep or undo the live changes before starting a robot procedure. Its result will save the installation.");
  if(cameras().some(c=>c.enabled&&c.source==="synthetic")&&status.bus?.kind!=="loopback")throw new Error("Use the loopback bus for virtual robot procedures, or disable simulated camera views before moving physical robots.");
  const endpoint={identify:"identify",calibrate:"calibrate",check:"check"}[action];
  const job=await api("POST",`/api/robots/${encodeURIComponent(selectedRobot)}/${endpoint}`,body);
  if(status.control?.robots?.[selectedRobot])status.control.robots[selectedRobot].calibration_job=job;
  updateLive();message("Procedure started. Watch the robot and the live result.");
}
async function action(name) {
  const [kind,...rest]=name.split(":"),arg=rest.join(":");
  if(kind==="step"){await navigateTo(arg);return;}
  if (kind==="next") {
    await flush();
    if (step==="sources" && !cameras().filter(c=>c.enabled).every(c=>hasLiveVideo(c.name))) {
      throw new Error("Wait for an image from every enabled source, or disable a camera you will set up later.");
    }
    if (step==="tags" && cfg.world.tags.some(t=>!checked("tag:"+t.id))) {
      throw new Error("Read each field tag before assigning its corner. You can also reopen an existing field from the step list.");
    }
    if (step==="field" && !fieldAssignmentsApplied()) throw new Error("Apply the four corner assignments before continuing.");
    if (dirty()) await keep();
    await navigateTo(arg);
    return;
  }
  if (kind==="show-camera-settings") { cameraSetupOpen = !cameraSetupOpen; render(); return; }
  if (kind==="choose-corner") { corner = Number(arg); render(); return; }
  if (kind==="start-coverage") {
    await flush();
    const robot = cfg.robots.find(r=>r.name===selectedRobot);
    if (!robot) return;
    trialData.current = await api("POST", "/api/vision/trials", {
      camera:selectedCamera, tag_id:robot.tag_id, motion:"coverage", duration:Number($("#coverage-duration").value),
    });
    updateLive();
    $("#robot-monitor")?.scrollIntoView({block:"nearest"});
    return;
  }
  if(kind==="camera-tab"){cameraTab=arg;cropMode=false;render();return;}
  if(kind==="robot-tab"){robotTab=arg;render();return;}
  if(kind==="robot"){selectedRobot=arg;if(step==="run"){step="robots";location.hash="robots";}render();return;}
  if(kind==="camera"){selectedCamera=arg;scan=null;cropMode=false;render();if(step==="field")await scanFieldView();return;}
  if(kind==="all-cameras"){allCameras=!allCameras;cropMode=false;render();return;}
  if(kind==="validate-tag"){
    await flush();
    if(!project)throw new Error("Create a project to retain these checks.");
    if (!hasLiveVideo(selectedCamera)) throw new Error("Choose a camera with live video.");
    const cameraName = selectedCamera, id = Number(arg), projectId = project.id;
    const result=await api("GET",`/api/setup/scan?duration=0.6&camera=${encodeURIComponent(cameraName)}`);
    if (project?.id!==projectId || step!=="tags") return;
    if (!result.tags.some(t=>t.id===id)) throw new Error(`Could not read tag #${id}. Hold it closer and improve lighting or focus, then retry.`);
    const preparation=copy(project.preparation||{});preparation.__checks ||= {};
    preparation.__checks[`tag:${id}`]={camera:cameraName,signature:validationSignature(),at:Date.now(),ids:[id],synthetic:cameras().find(c=>c.name===cameraName)?.source==="synthetic"};
    project=await api("PATCH",`/api/projects/${projectId}`,{preparation});render();message(`Tag #${id} read.`);return;
  }
  if(kind==="create-project"||kind==="copy-project"){
    await flush();const input=kind==="copy-project"?$("#new-project-name"):$("#project-name");
    project=await api("POST","/api/projects",{name:input.value,empty:!!$("#project-empty")?.checked});
    if(Object.keys(preparationDraft).length){project=await api("PATCH",`/api/projects/${project.id}`,{preparation:preparationDraft});preparationDraft={};}
    await changedExternally();location.hash="run";await go("run",false);message("Project saved. You can resume this installation later.");return;
  }
  if(kind==="rename-project"){project=await api("PATCH",`/api/projects/${project.id}`,{name:$("#project-name").value});await refreshProject();render();return;}
  if(kind==="load-project"){
    if(dirty())throw new Error("Keep or undo your live changes before loading another project.");
    await api("POST",`/api/projects/${arg}/load`);await changedExternally();location.hash="run";await go("run",false);message("Project loaded. Robots are stopped; check the installation before releasing Stop all.");return;
  }
  if (kind==="add-camera") {
    await flush();
    const sourceType = $("#new-camera-source").value;
    let index = cameras().length + 1;
    while (cameras().some(c=>c.name===`camera${index}`)) index++;
    const name = `camera${index}`;
    let usbIndex = 0;
    while (cameras().some(c=>c.source===String(usbIndex))) usbIndex++;
    const source = sourceType==="usb" ? String(usbIndex) : sourceType==="custom" ? $("#new-camera-url").value.trim() : sourceType;
    if (!source) throw new Error("Enter the stream URL or video file to add.");
    change("cameras", [...cfg.cameras, {name, source, enabled:true, mobile:copy(cfg.camera.mobile)}]);
    await flush();
    selectedCamera = name;
    render();
    return;
  }
  if (kind==="scan-tags") { await scanFieldView(); return; }
  if(kind==="scan-robot-tags"||kind==="scan-new-tags"){
    await flush();const result=await api("GET",`/api/setup/scan?duration=0.6&camera=${encodeURIComponent(selectedCamera)}`);
    robotTagCandidates=result.tags.filter(t=>!cfg.world.tags.some(w=>w.id===t.id));render();
    message(`Found ${robotTagCandidates.length} non-field tag(s). Choose the tag shown on the intended robot.`);return;
  }
  if(kind==="use-robot-tag"){
    if(dirty())throw new Error("Keep or undo your live settings before assigning a robot tag.");
    await api("POST",`/api/robots/${encodeURIComponent(selectedRobot)}/assign_tag`,{tag_id:Number(arg)});await changedExternally();return;
  }
  if(kind==="add-tag"){
    if(dirty())throw new Error("Keep or undo your live settings before adding a robot.");
    let index=1;while(cfg.robots.some(r=>r.name===`robot${index}`))index++;
    const name=`robot${index}`;await api("POST","/api/robots",{name,tag_id:Number(arg)});await changedExternally();selectedRobot=name;robotTab="prepare";render();return;
  }
  if(kind==="field-tag"){
    const id = Number(arg);
    if (cfg.robots.some(r=>r.tag_id===id)) throw new Error("That ID belongs to a robot. Use a separate printed tag for this corner.");
    cornerIds = cornerIds.map((previous,i)=>i===corner ? id : previous===id ? undefined : previous);
    corner = (corner+1)%4;
    render();
    return;
  }
  if(kind==="assign-field"){
    fieldWidth=Number($("#field-width").value);fieldHeight=Number($("#field-height").value);
    if(!(fieldWidth>0&&fieldHeight>0)||cornerIds.length!==4||new Set(cornerIds).size!==4||cornerIds.some(id=>!Number.isInteger(id)))throw new Error("Choose four different corner tags and positive field dimensions.");
    if(cornerIds.some(id=>cfg.robots.some(r=>r.tag_id===id)))throw new Error("A field corner cannot use the same tag ID as a robot. Choose separate printed tags.");
    const coords=[[0,fieldHeight],[fieldWidth,fieldHeight],[fieldWidth,0],[0,0]];
    change("world.tags",cornerIds.map((id,i)=>({id,x:coords[i][0],y:coords[i][1]})));await flush();render();message("Corner assignments are live. Check the plan, then continue.");return;
  }
  if(kind==="propose-field"){
    await flush();const data=await api("POST","/api/setup/propose_world",{camera:selectedCamera,duration:.6});
    change("world.tags",data.tags);await flush();const tags=data.tags;
    fieldWidth=Math.max(...tags.map(t=>t.x))-Math.min(...tags.map(t=>t.x));fieldHeight=Math.max(...tags.map(t=>t.y))-Math.min(...tags.map(t=>t.y));
    cornerIds=[[0,fieldHeight],[fieldWidth,fieldHeight],[fieldWidth,0],[0,0]].map(([x,y])=>tags.reduce((a,b)=>Math.hypot(b.x-x,b.y-y)<Math.hypot(a.x-x,a.y-y)?b:a).id);
    scan=data.scan;render();message("Field proposal applied. Check the dimensions and corner assignments before keeping it.");return;
  }
  if(kind==="crop-field"||kind==="clear-crop"){
    await flush();const before=copy(camera().crop);const data=await api("POST",`/api/cameras/${encodeURIComponent(selectedCamera)}/crop`,{mode:kind==="crop-field"?"field":"none",save:false});
    const path=`${camPath()}.crop`;if(!touched.has(path))touched.set(path,before);set(path,data.crop);cropMode=false;render();return;
  }
  if(kind==="draw-crop"){cropMode=!cropMode;allCameras=false;render();return;}
  if(kind==="add-robot"){
    if(dirty())throw new Error("Keep or undo your live settings before adding a robot.");
    await flush();const name=$("#new-robot-name").value.trim(),tag_id=Number($("#new-robot-tag").value);
    await api("POST","/api/robots",{name,tag_id});await changedExternally();selectedRobot=name;robotTab="prepare";render();message("Robot added. Prepare its driver and check its tag.");return;
  }
  if(kind==="refresh-discovery"){await api("GET","/api/discovery?refresh=true");status=await api("GET","/api/status");updateLive();message("ROS discovery refreshed.");return;}
  if(kind==="adopt"){if(dirty())throw new Error("Keep or undo your live settings before adding a robot.");await flush();await api("POST","/api/discovery/adopt",{name:arg});await changedExternally();selectedRobot=arg;robotTab="prepare";render();return;}
  if(kind==="identify-robot")return robotAction("identify");
  if(kind==="calibrate-robot")return robotAction("calibrate",{procedure:"full"});
  if(kind==="check-robot")return robotAction("check");
  if(kind==="cancel-robot-job"){if(selectedRobot)await api("DELETE",`/api/robots/${encodeURIComponent(selectedRobot)}/calibrate`);return;}
  if(kind==="start-trial"){
    await flush();const motion=$("#trial-motion").value;
    trialData.current=await api("POST","/api/vision/trials",{camera:selectedCamera,tag_id:Number($("#trial-tag").value),duration:Number($("#trial-duration").value),motion,speed:motion==="robot"?Number($("#trial-speed").value):null});renderTrials();updateLive();return;
  }
  if(kind==="cancel-trial"){await api("DELETE","/api/vision/trials/current");return;}
  if(kind==="place-robots"){await api("POST","/api/place",{});message("Robots are going to their saved start positions.");return;}
  if(kind==="home-here"){if(!selectedRobot)throw new Error("Select a robot.");if(dirty())throw new Error("Keep or undo your live settings before saving a start position.");await api("POST",`/api/robots/${encodeURIComponent(selectedRobot)}/home_here`);await changedExternally();message("Start position saved from the current observation.");return;}
  if(kind==="stop-one"){if(selectedRobot){await api("DELETE",`/api/robots/${encodeURIComponent(selectedRobot)}/goto`);await api("POST",`/api/robots/${encodeURIComponent(selectedRobot)}/request`,{stop:true});}return;}
  if(kind==="remove-item"){
    const parts=arg.split(":"),index=Number(parts.pop()),path=parts.join(":"),items=copy(get(path));items.splice(index,1);change(path,items);await flush();render();return;
  }
  if(kind==="add-item"){
    const spec=specAt(arg);change(arg,[...(get(arg)||[]),schemaDefault(resolveSchema(spec).items)]);await flush();render();return;
  }
}
function specAt(path) { let s=schema;for(const part of path.split(".")){s=resolveSchema(s);if(s.anyOf)s=resolveSchema(s.anyOf.find(v=>v.type!=="null"));s=s.type==="array"?s.items:s.properties?.[part]||{};}return resolveSchema(s); }

function attachCrop() {
  if(!cropMode)return;
  const box=$('[data-video]'),img=$('[data-stream]');if(!box||!img)return;
  let start=null,selection;
  const point=ev=>{
    const r=img.getBoundingClientRect(),w=img.naturalWidth,h=img.naturalHeight;if(!w||!h)return null;
    const scale=Math.min(r.width/w,r.height/h),dx=(r.width-w*scale)/2,dy=(r.height-h*scale)/2;
    return {x:Math.min(1,Math.max(0,(ev.clientX-r.left-dx)/(w*scale))),y:Math.min(1,Math.max(0,(ev.clientY-r.top-dy)/(h*scale))),dx,dy,w:w*scale,h:h*scale};
  };
  box.addEventListener("pointerdown",ev=>{if(ev.button!==0)return;start=point(ev);if(!start)return;ev.preventDefault();box.setPointerCapture(ev.pointerId);selection=document.createElement("div");selection.className="crop-selection";box.append(selection);});
  box.addEventListener("pointermove",ev=>{if(!start)return;const p=point(ev);selection.style.left=`${start.dx+Math.min(start.x,p.x)*start.w}px`;selection.style.top=`${start.dy+Math.min(start.y,p.y)*start.h}px`;selection.style.width=`${Math.abs(start.x-p.x)*start.w}px`;selection.style.height=`${Math.abs(start.y-p.y)*start.h}px`;});
  box.addEventListener("pointerup",ev=>{if(!start)return;const p=point(ev),old=camera().crop||[0,0,1,1];const c=[Math.min(start.x,p.x),Math.min(start.y,p.y),Math.max(start.x,p.x),Math.max(start.y,p.y)];start=null;selection?.remove();if(c[2]-c[0]<.05||c[3]-c[1]<.05){message("Draw a crop at least 5% of the image wide and high.",true);return;}change(`${camPath()}.crop`,[old[0]+c[0]*(old[2]-old[0]),old[1]+c[1]*(old[3]-old[1]),old[0]+c[2]*(old[2]-old[0]),old[1]+c[3]*(old[3]-old[1])]);cropMode=false;flush().then(render).catch(err=>message(err.message,true));});
  box.addEventListener("pointercancel",()=>{start=null;selection?.remove();});
}
function stopDrive() {
  if(!driveTimer)return;clearInterval(driveTimer);driveTimer=null;
  if(selectedRobot)api("POST",`/api/robots/${encodeURIComponent(selectedRobot)}/request`,{stop:true}).catch(()=>{});
}
function attachDrive() {
  for (const el of $$('[data-drive],#drive-hold')) {
    const start = () => {
      if (driveTimer || !selectedRobot) return;
      const problem = manualMovementProblem();
      if (problem) { message(problem,true); return; }
      const direction = el.dataset.drive || "forward";
      const speedInput = $("#drive-speed");
      const speed = Number(speedInput.value);
      if (!speedInput.value || !speedInput.validity.valid) {
        message("Enter a travel speed within the displayed range.",true);
        return;
      }
      const linear = direction==="forward" ? speed : direction==="reverse" ? -speed : 0;
      const angular = direction==="left" ? .55 : direction==="right" ? -.55 : 0;
      const send = () => {
        if (manualMovementProblem()) { stopDrive(); return; }
        api("POST",`/api/robots/${encodeURIComponent(selectedRobot)}/request`,{linear,angular,frame:"physical"})
          .catch(err=>{stopDrive();message(err.message,true);});
      };
      driveTimer = setInterval(send,150);
      send();
    };
    el.addEventListener("pointerdown",ev=>{
      if (ev.button!==0) return;
      ev.preventDefault();
      el.setPointerCapture(ev.pointerId);
      start();
    });
    for(const event of ["pointerup","pointercancel","lostpointercapture","blur"])el.addEventListener(event,stopDrive);
    el.addEventListener("keydown",ev=>{if(ev.code==="Space"||ev.code==="Enter"){ev.preventDefault();if(!ev.repeat)start();}});
    el.addEventListener("keyup",ev=>{if(ev.code==="Space"||ev.code==="Enter"){ev.preventDefault();stopDrive();}});
  }
}

function manualMovementProblem() {
  if (status.control?.estop) return "Release the stop in the header before moving.";
  if (!cfg.robots.some(r=>r.name===selectedRobot&&r.enabled)) return "Select an enabled robot.";
  if (status.gama?.last_request_age!=null&&status.gama.last_request_age<1) return "Pause GAMA commands before driving.";
  const control = status.control?.robots?.[selectedRobot];
  if (control?.calibration_job?.status==="running" || ["queued","moving","turning","waiting"].includes(control?.goal?.status)) return "Finish the current robot procedure before driving.";
  const obs = status.world?.robots?.[selectedRobot];
  if (!status.world?.valid || !obs?.visible || !(obs.age<.5)) return "Locate the field and show the robot tag before moving.";
  const enabledViews = cameras().filter(c=>c.enabled);
  if (status.bus?.kind==="loopback") {
    if (enabledViews.some(c=>c.source!=="synthetic")) return "Connect to ROS 2 to drive this installation.";
  } else {
    if (enabledViews.some(c=>c.source==="synthetic")) return "Disable the simulated views before driving a physical robot.";
    if (!status.presence?.[selectedRobot]?.online) return "Start this robot’s ROS driver before driving.";
  }
  return "";
}
async function savePreparation(el) {
  if(!selectedRobot)return;
  if(el.validity&&!el.validity.valid)throw new Error("Use a ROS distribution name with lowercase letters, digits or underscores.");
  const prep=copy(project?.preparation||preparationDraft);prep[selectedRobot]??={};prep[selectedRobot][el.dataset.prep]=el.type==="checkbox"?el.checked:el.value;
  if(project)project=await api("PATCH",`/api/projects/${project.id}`,{preparation:prep});
  else {preparationDraft=prep;message("Preparation is kept for this visit. Create a project to save it across restarts.");}
  if(["family","container","distro"].includes(el.dataset.prep))render();
}
async function inputChanged(el) {
  if(el.dataset.prep)return savePreparation(el);
  if(el.dataset.autoPath){change(el.dataset.autoPath,el.checked?null:10);await flush();render();return;}
  if(el.dataset.path){
    if(!el.validity.valid)return;
    let value=el.type==="checkbox"?el.checked:el.dataset.select!==undefined?JSON.parse(el.value):el.dataset.string!==undefined?el.value:el.value===""?null:Number(el.value);
    if(typeof value==="number"&&!Number.isFinite(value))return;
    change(el.dataset.path,value);
    const autoEl=$(`[data-auto-path="${CSS.escape(el.dataset.path)}"]`);if(autoEl)autoEl.checked=value===null;
    const sliderEl=$(`[data-range="${CSS.escape(el.dataset.path)}"]`);if(sliderEl){sliderEl.disabled=value===null;if(value!==null)sliderEl.value=value;}
    if(el.dataset.path==="detector.mode"||el.dataset.path==="detector.compare"){await flush();render();}
    return;
  }
  if(el.dataset.jsonPath){let value;try{value=JSON.parse(el.value);}catch{throw new Error("Enter valid JSON before applying this setting.");}change(el.dataset.jsonPath,value);return;}
  if(el.id==="camera-select"){selectedCamera=el.value;scan=null;cropMode=false;render();if(step==="field")await scanFieldView();return;}
  if(el.id==="new-camera-source"){$("#new-camera-url-row").hidden=el.value!=="custom";return;}
  if(el.id==="corner-tag-choice"&&el.value){await action("field-tag:"+el.value);return;}
  if(el.id==="source-kind"){
    const sources={mobile:"mobile",synthetic:"synthetic",usb:"0",custom:""};
    if(el.value==="custom"){
      const control=document.createElement("div");control.className="field-stack";control.innerHTML='<label for="new-custom-source">Stream URL or video path</label><input id="new-custom-source" placeholder="rtsp://… or a file path"><button type="button" id="use-custom-source">Use this source</button>';
      el.parentElement.after(control);$("#use-custom-source").onclick=async()=>{const src=$("#new-custom-source").value.trim();if(!src)return message("Enter the stream URL or video path.",true);change(`${camPath()}.source`,src);await flush();render();};return;
    }
    change(`${camPath()}.source`,sources[el.value]);await flush();render();return;
  }
  if(el.id==="active-corner"){corner=Number(el.value);renderTagOverlay();return;}
  if(el.dataset.cornerIndex!==undefined){cornerIds[Number(el.dataset.cornerIndex)]=el.value===""?undefined:Number(el.value);return;}
  if(el.id==="field-width")fieldWidth=Number(el.value);
  if(el.id==="field-height")fieldHeight=Number(el.value);
  if(el.id==="run-robot-select"){stopDrive();selectedRobot=el.value;return;}
  if(el.id==="setup-robot-select"){stopDrive();selectedRobot=el.value;render();return;}
  if(el.id==="import-project"){
    const file=el.files?.[0];if(!file)return;if(file.size>20*1024*1024)throw new Error("Project files must be smaller than 20 MB.");
    const data=JSON.parse(await file.text());if(!data.config||!data.name)throw new Error("This file is not an exported TANGO project.");
    if(dirty())throw new Error("Keep or undo your current changes before importing a project.");
    project=await api("POST","/api/projects",{name:data.name,config:data.config});
    const metadata={};for(const key of ["step","preparation","notes"])if(data[key]!==undefined)metadata[key]=data[key];
    if(Object.keys(metadata).length)project=await api("PATCH",`/api/projects/${project.id}`,metadata);
    await changedExternally();await go("run",false);location.hash=step;message("Project imported. Check the live installation before releasing Stop all.");
  }
}
async function boot() {
  if(booting)return;booting=true;
  try {
    [cfg,schema,status]=await Promise.all([api("GET","/api/config"),api("GET","/api/config/schema"),api("GET","/api/status")]);
    await refreshProject();lastCfgAt=Date.now();selectedCamera=cfg.camera.name;
    readFieldAssignments();
    const requested=location.hash.slice(1);step=steps.some(([id])=>id===requested)?requested:"project";
    if(!camStatus()?.processed_size)cameraTab="connect";
    $("#connection").hidden=true;render();if(step==="field")void scanFieldView().catch(err=>message(err.message,true));
  } catch(err){$("#connection").hidden=false;$("#connection").textContent=`Cannot connect: ${err.message}. Check that the middleware is running, then try again.`;message(err.message,true);}
  finally{booting=false;}
}
async function poll() {
  if(polling||!cfg)return;polling=true;
  try {
    status=await api("GET","/api/status");$("#connection").hidden=true;
    if(!dirty()&&!sending&&!pending.size&&Date.now()-lastCfgAt>3000&&!$("#workspace").contains(document.activeElement)){
      const fresh=await api("GET","/api/config");lastCfgAt=Date.now();
      if(JSON.stringify(fresh)!==JSON.stringify(cfg)){cfg=fresh;await refreshProject();render();}
    }
    if(Date.now()-lastTrialsAt>1000&&(step==="run"||step==="recognition"||step==="robots"||trialData.current?.status==="recording")){trialData=await api("GET","/api/vision/trials");lastTrialsAt=Date.now();renderTrials();}
    updateLive();
  } catch(err){$("#connection").hidden=false;$("#connection").textContent="Connection interrupted. The displayed image and measurements may be old. Reconnecting…";}
  finally{polling=false;}
}
document.addEventListener("click",ev=>{
  const el=ev.target.closest("[data-action],[data-step]");if(!el)return;
  ev.preventDefault();
  const lockButton = /^(add-camera|validate-tag|assign-field|start-coverage)(:|$)/.test(el.dataset.action||"");
  if (lockButton) el.disabled = true;
  Promise.resolve(el.dataset.step?navigateTo(el.dataset.step):action(el.dataset.action))
    .catch(err=>message(err.message,true))
    .finally(()=>{if(lockButton&&el.isConnected){el.disabled=false;updateLive();}});
});
document.addEventListener("change",ev=>inputChanged(ev.target).catch(err=>message(err.message,true)));
document.addEventListener("input",ev=>{
  const el=ev.target;
  if(el.dataset.path&&el.type==="number"&&el.value!==""&&el.validity.valid){inputChanged(el).catch(err=>message(err.message,true));return;}
  if(!el.dataset.range)return;
  const v=Number(el.value),path=el.dataset.range;const numberEl=$(`[data-path="${CSS.escape(path)}"]`);if(numberEl)numberEl.value=v;change(path,v);
});
window.addEventListener("hashchange",()=>{const target=location.hash.slice(1);if(steps.some(([id])=>id===target))go(target).catch(err=>message(err.message,true));});
window.addEventListener("blur",stopDrive);document.addEventListener("visibilitychange",()=>{if(document.hidden)stopDrive();});window.addEventListener("pagehide",stopDrive);
document.addEventListener("keydown",ev=>{if(ev.code==="Space"&&!/^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(ev.target.tagName)&&!ev.target.isContentEditable){ev.preventDefault();api("POST","/api/estop",{on:true}).then(poll).catch(err=>message(err.message,true));}});
$("#stop-all").onclick=()=>{stopDrive();api("POST","/api/estop",{on:true}).then(poll).catch(err=>message(err.message,true));};
$("#release-stop").onclick=()=>api("POST","/api/estop",{on:false}).then(poll).catch(err=>message(err.message,true));
$("#project-switch").onclick=()=>{location.hash="project";go("project").catch(err=>message(err.message,true));};
$("#keep-settings").onclick=()=>keep().then(()=>message("Settings saved to the installation.")).catch(err=>message(err.message,true));
$("#undo-settings").onclick=()=>undo().catch(err=>message(err.message,true));
document.addEventListener("click",ev=>{if(ev.target.id==="retry")boot();});
window.addEventListener("resize",renderTagOverlay);
const appHeader = $(".app-header");
new ResizeObserver(()=>{
  document.documentElement.style.setProperty("--guide-top", appHeader.offsetHeight+"px");
}).observe(appHeader);
boot();setInterval(poll,600);

function validationSignature(){return cfg.detector.family;}
function checked(key){
  const stored = project?.preparation?.__checks?.[key];
  const virtual = cameras().filter(c=>c.enabled).every(c=>c.source==="synthetic");
  return stored?.signature===validationSignature() && (!stored.synthetic || virtual);
}
function welcomeScreen(){
  return heading("Open an installation.","Reopen a saved project, import one, or create an installation and follow its setup.")+`<div class="start-layout"><section><h2>Saved projects</h2>${projectList.length?`<ul class="project-list">${projectList.map(p=>`<li><div><h3>${e(p.name)}</h3><p>${p.cameras} cameras · ${p.robots} robots</p></div>${button(`load-project:${p.id}`,"Open project","primary")}</li>`).join("")}</ul>`:'<p class="empty">No saved installation yet. Create your first project to get started.</p>'}${project?button("step:run","Return to current installation"):""}<details><summary>Import a project</summary><p class="help">Choose a TANGO project JSON export. Readiness will be checked again.</p><input id="import-project" type="file" accept="application/json,.json"></details></section><section><h2>Create an installation</h2><p class="help">Keep the current configuration as a starting point, then verify each part with live video.</p><label class="field-stack">Project name<input id="project-name" maxlength="120" placeholder="Workshop arena"></label><label class="check-row"><input id="project-empty" type="checkbox" checked><span>Add robots one at a time<small>Start without the currently configured robots.</small></span></label>${button("create-project","Create project","primary")}</section></div>`;
}
async function navigateTo(target) {
  await go(target);
  history.replaceState(null,"", "#"+step);
}

function hasLiveVideo(name) {
  const current = camStatus(name);
  return !!current?.processed_size && current.performance?.stale===false;
}

function simpleCamera({fps=false, overlay=false, crop=false}={}) {
  const options = cameras().map(c=>`<option value="${e(c.name)}" ${c.name===selectedCamera?"selected":""}>${e(c.name)}${c.enabled?"":" (disabled)"}</option>`).join("");
  return `<div class="toolbar"><label for="camera-select">Camera view</label><select id="camera-select">${options}</select></div>
    ${camera().enabled?video(camera(),{overlay,crop}):'<p class="empty">This source is disabled.</p>'}
    ${fps?'<p class="source-rate" data-live="source-rate"></p>':""}`;
}

function sourcesScreen() {
  const sources = cameras().map(c=>`<li>
    ${button("camera:"+c.name,c.name,c.name===selectedCamera?"selected":"",'aria-pressed="'+(c.name===selectedCamera)+'"')}
    <span class="source-rate" data-source-status="${e(c.name)}"></span>
  </li>`).join("");
  return heading("Connect all your video sources.", "Add every camera you plan to use. Overlapping views cover more of the field and help keep robots in view when one camera loses them.")
    + `<div class="stage-grid"><section>
      <ul class="source-list" aria-label="Project cameras">${sources}</ul>
      <div class="source-add">
        <label>New source type<select id="new-camera-source">${sourceOptions("mobile")}</select></label>
        ${button("add-camera","Add camera","primary")}
        <label class="field-stack" id="new-camera-url-row" hidden>Stream URL or video file<input id="new-camera-url"></label>
      </div>
      <p class="help download-app">Use a phone as a camera with <a href="https://github.com/projet-tango/tango-camera-mobile/releases" target="_blank" rel="noopener">Tango Camera for Android</a>.</p>
      ${camera().enabled?video(camera()):'<p class="empty">This source is disabled.</p>'}
      <details><summary>When to use Recognition &amp; performance</summary>
        <p class="help">Once the field and robots are in view, use it to compare tag tracking, tune processing speed and run motion trials.</p>
        <a href="#recognition">Open Recognition &amp; performance</a>
      </details>
    </section><section>
      ${sourceControls()}
    </section></div>` + next("tags","Continue to tag reading");
}

function tagsScreen() {
  const fieldTags = cfg.world.tags.map(t=>t.id);
  const required = [...new Set([...fieldTags,...cfg.robots.filter(r=>r.enabled).map(r=>r.tag_id)])];
  const current = required.find(id=>!checked("tag:"+id));
  return heading("Read each printed tag.", "Hold one tag facing the lens, with the whole black square and white border visible.")
    + `<div class="stage-grid"><section>${simpleCamera()}</section><section>
      <div class="tag-instruction" aria-hidden="true"><span></span></div>
      <h2>${current==null?"All listed tags have been read":"Present tag #"+current}</h2>
      <p class="help">Hold it still for a moment. If it cannot be read, move it closer and check the focus and light.</p>
      ${current==null?"":button("validate-tag:"+current,"Read tag #"+current,"primary")}
      <ul class="tag-checks">${required.map(id=>`<li><span>Tag #${id} · ${fieldTags.includes(id)?"Field":"Robot"}</span>
        <span data-state="${checked("tag:"+id)?"ok":"pending"}">${checked("tag:"+id)?"Read":"To read"}</span></li>`).join("")}</ul>
      <a href="/print/tags?which=all" target="_blank" rel="noopener">Print project tags</a>
      ${fullSettings("detector.family",schema.$defs.DetectorConfig.properties.family,"Printed tag family")}
    </section></div>` + next("field","Assign the field corners");
}

function readFieldAssignments() {
  const tags = cfg.world.tags;
  const xs = tags.map(tag=>tag.x), ys = tags.map(tag=>tag.y);
  const left = Math.min(...xs), right = Math.max(...xs), bottom = Math.min(...ys), top = Math.max(...ys);
  fieldWidth = tags.length && right>left ? right-left : 1.6;
  fieldHeight = tags.length && top>bottom ? top-bottom : 1;
  cornerIds = [[left,top],[right,top],[right,bottom],[left,bottom]].map(([x,y])=>tags.find(t=>t.x===x&&t.y===y)?.id);
  corner = 0;
  scan = null;
}

function fieldAssignmentsApplied() {
  if (cornerIds.length!==4 || new Set(cornerIds).size!==4 || cornerIds.some(id=>id==null)) return false;
  const tags = cfg.world.tags;
  if (tags.length!==4) return false;
  const [a,b,c,d] = cornerIds.map(id=>tags.find(t=>t.id===id));
  return !!(a&&b&&c&&d && a.x===d.x && b.x===c.x && a.y===b.y && c.y===d.y && a.x<b.x && a.y>d.y
    && Math.abs(b.x-a.x-fieldWidth)<.0001 && Math.abs(a.y-d.y-fieldHeight)<.0001);
}

async function scanFieldView() {
  if (step!=="field" || !hasLiveVideo(selectedCamera)) return;
  const request = ++scanVersion, cameraName = selectedCamera;
  await flush();
  const found = await api("GET","/api/setup/scan?duration=0.6&camera="+encodeURIComponent(cameraName));
  if (request!==scanVersion || step!=="field" || selectedCamera!==cameraName) return;
  scan = found;
  render();
}

function cornerState(id) {
  const measuring = (status.cameras||[]).filter(c=>hasLiveVideo(c.name)&&c.corner_reads?.age_s!=null&&c.corner_reads.age_s<1.3);
  const reads = measuring.map(c=>({name:c.name,total:c.corner_reads.samples, ...c.corner_reads.tags[id]}));
  const stable = reads.filter(r=>r.total>=3&&r.seen===r.total);
  if (stable.length) return {label:"Stable",tone:"ok",views:stable.map(r=>r.name).join(", ")};
  const seen = reads.filter(r=>r.seen>0);
  if (seen.length) {
    const most = [...seen].sort((a,b)=>b.seen/b.total-a.seen/a.total)[0];
    const detail = `${most.name} · ${most.seen}/${most.total} reads · ${most.losses} dropouts`;
    return {label:most.total<3?"Measuring":"Intermittent",tone:"warn",views:detail};
  }
  return {label:measuring.length?"Missing":"Waiting for reads",tone:measuring.length?"bad":"pending",views:""};
}

function placementReadings() {
  if (cfg.world.tags.length!==4) return '<p><a href="#field">Assign four field corners first</a>.</p>';
  const list = cornerNames.map((name,i)=>{
    const id = cornerIds[i];
    const read = id==null ? {label:"Unassigned"} : cornerState(id);
    return `<li><div><strong>${e(name)}${id==null?"":" · #"+id}</strong><small>${e(read.views||"")}</small></div>
      <span data-state="${read.tone||"pending"}">${read.label}</span></li>`;
  }).join("");
  return `<ul class="corner-readings">${list}</ul><p class="help">${status.world?.valid?"Field mapped to GAMA.":"Waiting for enough corner observations to map the field."}</p>`;
}

function fieldPlan(mode) {
  return `<div class="field-diagram guide-plan" data-field-view="${mode}">${fieldSVG(mode)}</div>`;
}

function fieldSVG(mode="run") {
  const tags = cfg.world.tags;
  if (tags.length<3) return '<p class="empty">Connect video and assign the field corners to build this view.</p>';
  const xs = tags.map(t=>t.x),ys = tags.map(t=>t.y);
  const left = Math.min(...xs),bottom = Math.min(...ys),width = Math.max(...xs)-left||1,height = Math.max(...ys)-bottom||1;
  const maxWidth = 536, maxHeight = 280;
  const scale = Math.min(maxWidth/width,maxHeight/height), w = width*scale, h = height*scale;
  const x0 = (620-w)/2, y0 = (366-h)/2;
  const px = x=>x0+(x-left)*scale, py = y=>y0+h-(y-bottom)*scale;
  const covered = mode==="robots" ? coverageReport()?.summary?.coverage?.zones||[] : [];
  const regionGrid = mode==="robots" ? Array.from({length:9},(_,i)=>`<rect x="${x0+(i%3)*w/3}" y="${y0+Math.floor(i/3)*h/3}" width="${w/3}" height="${h/3}" fill="${covered.includes(i)?"#e4f4e8":"#fff"}" stroke="#c6c6c6"/>`).join("") : "";
  const markers = tags.map(tag=>{
    const state = mode==="placement" ? cornerState(tag.id) : null;
    const colors = {ok:"#17613c",warn:"#835300",bad:"#ae1827",pending:"#555"};
    return `<rect x="${px(tag.x)-7}" y="${py(tag.y)-7}" width="14" height="14" rx="2" fill="${colors[state?.tone]||"#111"}"><title>Tag #${tag.id}${state?" · "+state.label:""}</title></rect>
      <text x="${px(tag.x)}" y="${py(tag.y)+(tag.y-bottom>height/2?-14:24)}" text-anchor="middle">#${tag.id}</text>`;
  }).join("");
  const robots = mode==="placement" ? "" : Object.entries(status.world?.robots||{}).map(([name,r])=>{
    if (!r.ever_seen || !Number.isFinite(r.x) || !Number.isFinite(r.y) || !status.world?.valid) return "";
    const x = Math.max(24,Math.min(596,px(r.x))), y = Math.max(28,Math.min(340,py(r.y)));
    return `<g opacity="${r.visible?1:.45}" transform="translate(${x} ${y})"><circle r="12" fill="${r.visible?"#ff2975":"#ddd"}" stroke="#111" stroke-width="${name===selectedRobot?3:1}"/>
      <path d="M0 0 L18 0" stroke="#111" stroke-width="2" transform="rotate(${-r.theta*180/Math.PI})"/>
      <text y="-20" text-anchor="middle">${e(name)}${r.visible?"":" (last seen)"}</text></g>`;
  }).join("");
  return `<svg viewBox="0 0 620 390" role="img" aria-label="GAMA field plan">
    <rect x="${x0}" y="${y0}" width="${w}" height="${h}" fill="white" stroke="#111" stroke-width="2"/>
    ${regionGrid}${markers}${robots}
    <text x="310" y="382" text-anchor="middle">${fmt(width,2)} × ${fmt(height,2)} m · ${status.world?.valid?"field mapped":"awaiting field mapping"}</text>
  </svg>`;
}

function coverageReport(name=selectedRobot) {
  const reports = [trialData.current,...trialData.trials].filter(t=>t?.protocol?.motion==="coverage"&&t.robot===name);
  return reports[0];
}
function coveragePassed(report) {
  const coverage = report?.summary?.coverage;
  const settings = report?.settings?.installation;
  const robot = cfg.robots.find(r=>r.name===report?.robot);
  if (!settings || !robot || report.status!=="complete" || coverage?.zones.length!==9 || !coverage.samples || coverage.fresh_samples!==coverage.samples) return false;
  return settings.tag_id===robot.tag_id && ["camera","cameras","detector","world"].every(key=>JSON.stringify(settings[key])===JSON.stringify(cfg[key]));
}
function coverageTable(coverage) {
  return `<p><strong>${coverage.zones.length}/9 areas observed</strong> · ${coverage.losses} tracking interruptions</p>
    <p class="help">Located in ${coverage.fresh_samples}/${coverage.samples} samples. Green means a position less than 250 ms old was measured in that area.</p>`;
}
function coverageResult() {
  const report = coverageReport();
  if (!report) return '<p class="help">No coverage run recorded for this robot yet.</p>';
  const result = report.summary?.coverage;
  return `<p class="help">${report.status==="recording"?`Recording · ${fmt(report.elapsed,0)} / ${report.protocol.duration} s`:e(pretty(report.status))}${report.synthetic?" · simulated":""}</p>
    ${result?coverageTable(result):""}${report.status!=="recording"&&!report.save_error?`<a href="/api/vision/trials/${report.id}">Download coverage report</a>`:""}`;
}

function installationChecklist() {
 const hasVideo=cameras().filter(c=>c.enabled).every(c=>hasLiveVideo(c.name)),tags=[...cfg.world.tags.map(t=>t.id),...cfg.robots.filter(r=>r.enabled).map(r=>r.tag_id)];
 const enabledRobots = cfg.robots.filter(r=>r.enabled);
 const robotsChecked = enabledRobots.length>0 && enabledRobots.every(r=>
   ((status.bus?.kind==="loopback"&&cameras().filter(c=>c.enabled).every(c=>c.source==="synthetic"))||status.presence?.[r.name]?.online) &&
   project?.preparation?.[r.name]?.motion_checked && coveragePassed(coverageReport(r.name)));
 const checkpoints=[
   ["sources","Connect video",hasVideo],
   ["tags","Read each printed tag",tags.length>0&&tags.every(id=>checked("tag:"+id))],
   ["field","Assign field corners",fieldAssignmentsApplied()&&status.world?.valid],
   ["camera","Check stable corner readings",cfg.world.tags.length===4&&cfg.world.tags.every(t=>cornerState(t.id).label==="Stable")],
   ["robots","Verify robot movement and coverage",robotsChecked],
   ["gama","Connect GAMA",status.gama?.last_request_age!=null&&status.gama.last_request_age<2],
   ["recognition","Record a recognition trial",trialData.trials.some(t=>t.protocol.motion!=="coverage"&&t.status==="complete"
     && Object.values(t.summary?.pipelines||{}).some(p=>p.observed_frames>0)
     && JSON.stringify(t.settings?.detector)===JSON.stringify(cfg.detector)
     && cameras().some(c=>JSON.stringify(t.settings?.camera)===JSON.stringify(c)))],
 ];
 const nextCheck=checkpoints.find(([, ,done])=>!done)||checkpoints[6];
 return `<h2>${checkpoints.every(([, ,done])=>done)?"Setup checks complete":"Next: "+e(nextCheck[1].toLowerCase())}</h2>
   ${button("step:"+nextCheck[0],"Continue setup","primary")}
   <ol class="setup-checks">${checkpoints.map(([id,title,done])=>`<li><span class="check-state">${done?"Verified":"To check"}</span>${button("step:"+id,title,"quiet")}</li>`).join("")}</ol>
   ${button("step:project","Switch project")}`;
}

function runScreen() {
 return heading(project?.name||"Your installation","The field is your workspace. Follow the next setup action, or open a setting below to adjust it.")+`<div class="installation-layout"><section>${fieldPlan("run")}<div class="quick-settings">${[["sources","Video sources"],["field","Field & corners"],["camera","Camera settings"],["robots","Robot settings"],["recognition","Recognition & robustness"]].map(([id,title])=>`<details><summary>${title}</summary><p class="help">Open the dedicated workspace with live video, precise values and measurements.</p>${id==="camera"?cameraControls(true):id==="recognition"?select("detector.mode","Robot tag tracking",[["detection","Detection"],["klt","KLT"]])+number("detector.decimate","Downsampling","×",{min:1,max:8,step:.1}):""}${button(`step:${id}`,`Open ${title.toLowerCase()}`)}</details>`).join("")}</div><details><summary>Drive and inspect robots</summary>${drivingScreen()}</details></section><aside id="installation-checklist">${installationChecklist()}</aside></div>`;
}
