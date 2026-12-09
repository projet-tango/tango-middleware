"use strict";
// The scene: a top view of the field drawn from the middleware's measurements.
// Physical frame in metres (x right, y up), drawn with the GAMA grid on top. Only the
// selected robot is annotated (red ring, its next move); trails are an optional layer.
const Scene = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs = {}, text) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) e.setAttribute(k, v);
    if (text !== undefined) e.textContent = text;
    return e;
  };
  let svg, opts, view = null, staticKey = "", picking = false;
  const gStatic = () => svg.querySelector("#g-static");
  const robots = new Map(); // name -> { g, body, ring, chip, chipText, chipBg }

  function init(svgEl, options) {
    svg = svgEl; opts = options;
    svg.append(el("g", { id: "g-static" }), el("g", { id: "g-trails" }), el("g", { id: "g-notes" }), el("g", { id: "g-robots" }));
    svg.addEventListener("click", ev => {
      if (ev.target.closest(".robot")) return;
      if (picking && view) {
        const r = svg.getBoundingClientRect();
        const [x, y] = toWorld(ev.clientX - r.left, ev.clientY - r.top);
        opts.onPick(x, y);
        return;
      }
      opts.onSelect(null);
    });
    new ResizeObserver(() => { staticKey = ""; opts.onResize && opts.onResize(); }).observe(svg);
  }

  function setPicking(on) { picking = on; svg.classList.toggle("picking", on); }

  // ------------------------------------------------------------ geometry
  function bboxOf(points) {
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }
  function fit(b) {
    const W = svg.clientWidth || 800, H = svg.clientHeight || 600;
    const pad = W < 400 ? 24 : 56;
    const dx = Math.max(b[2] - b[0], 0.2), dy = Math.max(b[3] - b[1], 0.2);
    const place = (left, bottom, top = 0) => {
      const s = Math.min((W - left - 2 * pad) / dx, (H - bottom - top - 2 * pad - 20) / dy);
      return { s, ox: left + (W - left - dx * s) / 2, oy: top + (H - bottom - top - dy * s) / 2 + 10 };
    };
    let p = place(0, 0);
    // keep the field clear of the video inset: bottom left on wide screens (shift right or up,
    // whichever keeps the field larger), a thumbnail at the top on phones (shift down)
    const pip = opts.reserve ? opts.reserve() : null;
    if (pip && pip.top) {
      if (p.oy - 20 < pip.top) p = place(0, 0, pip.top - pad + 8);
    } else if (pip && p.ox - 20 < pip.w && p.oy + dy * p.s + 20 > H - pip.h) {
      const a = place(pip.w, 0), b = place(0, pip.h);
      p = a.s >= b.s ? a : b;
    }
    const { s, ox, oy } = p;
    return { s, W, H, x0: b[0], y1: b[3], ox, oy };
  }
  const P = (x, y) => [view.ox + (x - view.x0) * view.s, view.oy + (view.y1 - y) * view.s];
  const toWorld = (px, py) => [view.x0 + (px - view.ox) / view.s, view.y1 - (py - view.oy) / view.s];
  function inv3(m) {
    const [a, b, c] = m[0], [d, e, f] = m[1], [g, h, i] = m[2];
    const A = e * i - f * h, B = -(d * i - f * g), C = d * h - e * g, det = a * A + b * B + c * C;
    if (Math.abs(det) < 1e-12) return null;
    return [[A / det, -(b * i - c * h) / det, (b * f - c * e) / det],
            [B / det, (a * i - c * g) / det, -(a * f - c * d) / det],
            [C / det, -(a * h - b * g) / det, (a * e - b * d) / det]];
  }
  const apply = (m, x, y) => [m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2]];
  function niceStep(span) {
    const raw = span / 8, p = 10 ** Math.floor(Math.log10(raw)), m = raw / p;
    return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p;
  }

  // ------------------------------------------------------------ static layer: floor, tags, GAMA grid
  function drawStatic(status, cfg, layers) {
    const w = status.world, tags = cfg.world.tags || [];
    const poly = (w.bounds && w.bounds.length >= 3) ? w.bounds : null;
    const pts = [...tags.map(t => [t.x, t.y]), ...(poly || [])];
    if (!pts.length) { view = null; return false; }
    const b = bboxOf(pts);
    view = fit(b);
    const key = JSON.stringify([view.W, view.H, view.ox, b, tags, poly, w.physical_to_logical, w.logical, layers.plan, layers.grid, w.world_tags_visible]);
    if (key === staticKey) return true;
    staticKey = key;
    const g = gStatic(); g.innerHTML = "";
    const floor = poly || [[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]];
    g.append(el("polygon", { points: floor.map(p => P(...p).join(",")).join(" "), class: "floor" + (layers.plan ? "" : " faint") }));

    // GAMA grid, mapped from logical units
    const M = w.physical_to_logical, Mi = M && inv3(M), L = w.logical;
    if (layers.grid && Mi && L) {
      const gg = el("g", { class: "grid" });
      const step = niceStep(Math.max(L.width, L.height));
      const line = (a, c, major) => { const [p, q] = [P(...apply(Mi, ...a)), P(...apply(Mi, ...c))];
        gg.append(el("line", { x1: p[0], y1: p[1], x2: q[0], y2: q[1], class: major ? "major" : "" })); };
      for (let x = 0; x <= L.width + 1e-9; x += step) line([x, 0], [x, L.height], Math.abs(x % (step * 5)) < 1e-9);
      for (let y = 0; y <= L.height + 1e-9; y += step) line([0, y], [L.width, y], Math.abs(y % (step * 5)) < 1e-9);
      // labels on the edges that hold the GAMA origin
      const c0 = P(...apply(Mi, L.width / 2, L.height / 2));
      const out = (p, dist) => { const dx = p[0] - c0[0], dy = p[1] - c0[1], n = Math.hypot(dx, dy) || 1; return [p[0] + dx / n * dist, p[1] + dy / n * dist]; };
      for (let x = step * 2; x < L.width - step * 0.5; x += step * 2) {
        const p = P(...apply(Mi, x, 0)), q = P(...apply(Mi, x, L.height)); const edge = [p[0], p[1] + (p[1] < q[1] ? -12 : 18)];
        gg.append(el("text", { x: edge[0], y: edge[1], class: "glabel", "text-anchor": "middle" }, +x.toFixed(6)));
      }
      for (let y = step * 2; y < L.height - step * 0.5; y += step * 2) {
        const p = P(...apply(Mi, 0, y)), q = P(...apply(Mi, L.width, y)); const edge = [p[0] + (p[0] < q[0] ? -8 : 8), p[1] + 4];
        gg.append(el("text", { x: edge[0], y: edge[1], class: "glabel", "text-anchor": p[0] < q[0] ? "end" : "start" }, +y.toFixed(6)));
      }
      const o = P(...apply(Mi, 0, 0)), ox = P(...apply(Mi, step * 2, 0)), oy = P(...apply(Mi, 0, step * 2));
      const ax = (a, c, label) => { const dx = c[0] - a[0], dy = c[1] - a[1], n = Math.hypot(dx, dy);
        const e = [a[0] + dx / n * 28, a[1] + dy / n * 28];
        gg.append(el("line", { x1: a[0], y1: a[1], x2: e[0], y2: e[1], class: "axisline" }));
        const lp = out(e, 0); gg.append(el("text", { x: lp[0] + (dx ? 4 : -6), y: lp[1] + (dy ? 12 : -5), class: "axislabel", "text-anchor": dx ? "start" : "end" }, label)); };
      ax(o, ox, "x"); ax(o, oy, "y");
      if (view.W > 500) gg.append(el("text", { x: view.W - 12, y: view.H - 12, class: "glabel", "text-anchor": "end" }, `GAMA world ${+L.width.toFixed(3)} × ${+L.height.toFixed(3)} · origin ${L.origin.replace("_", " ")}`));
      g.append(gg);
    }

    // boundary tags with registration marks: where the field is locked
    if (layers.plan) {
      const seen = new Set(w.world_tags_visible || []);
      for (const t of tags) {
        const [x, y] = P(t.x, t.y), r = 9, on = seen.has(t.id);
        const m = el("g", { class: "regmark" + (on ? "" : " missing") });
        m.append(el("circle", { cx: x, cy: y, r: r + 5 }), el("rect", { x: x - r / 1.6, y: y - r / 1.6, width: r * 1.25, height: r * 1.25 }),
          el("line", { x1: x - r - 11, x2: x + r + 11, y1: y, y2: y }), el("line", { x1: x, x2: x, y1: y - r - 11, y2: y + r + 11 }),
          el("text", { x: x + r + 8, y: y - r - 4, class: "taglabel" }, `${t.id}`));
        m.append(el("title", {}, `Boundary tag ${t.id} at (${t.x}, ${t.y}) m${on ? "" : " · not seen now"}`));
        g.append(m);
      }
    }
    return true;
  }

  // ------------------------------------------------------------ robots
  function robotGroup(name) {
    let r = robots.get(name);
    if (r) return r;
    const g = el("g", { class: "robot", tabindex: "0", role: "button", "aria-label": `Select ${name}` });
    const ring = el("circle", { r: 22, class: "ring" });
    const body = el("path", { d: "M 16 0 L -10 10.5 L -5.5 0 L -10 -10.5 Z", class: "body" });
    const chipBg = el("rect", { class: "chip", rx: 2, height: 18 });
    const chipText = el("text", { class: "chiptext" });
    g.append(ring, body, chipBg, chipText);
    g.addEventListener("click", ev => { ev.stopPropagation(); opts.onSelect(name); });
    g.addEventListener("keydown", ev => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); ev.stopPropagation(); opts.onSelect(name); } });
    svg.querySelector("#g-robots").append(g);
    r = { g, ring, body, chipBg, chipText };
    robots.set(name, r);
    return r;
  }

  function update(status, cfg, sel, layers, trails) {
    if (!svg) return;
    const ok = drawStatic(status, cfg, layers);
    const empty = svg.parentElement.querySelector(".planempty");
    if (!ok) {
      empty.hidden = false;
      empty.textContent = "No field yet. Open Setup to scan the boundary tags, the plan appears as soon as they are known.";
      for (const r of robots.values()) r.g.remove(); robots.clear();
      return;
    }
    empty.hidden = true;
    const w = status.world, ctl = status.control.robots, unit = w.logical.heading_unit === "deg" ? "°" : " rad";
    const names = Object.keys(w.robots);
    for (const [n, r] of robots) if (!names.includes(n)) { r.g.remove(); robots.delete(n); }

    // trails
    const gt = svg.querySelector("#g-trails"); gt.innerHTML = "";
    if (layers.trails) for (const [n, tr] of Object.entries(trails)) {
      if (tr.length < 2) continue;
      gt.append(el("polyline", { points: tr.map(p => P(p[0], p[1]).join(",")).join(" "), class: "trail" + (n === sel ? " sel" : "") }));
    }

    const gn = svg.querySelector("#g-notes"); gn.innerHTML = "";
    for (const n of names) {
      const o = w.robots[n], c = ctl[n] || {}, r = robotGroup(n);
      if (!o.ever_seen) { r.g.style.display = "none"; continue; }
      r.g.style.display = "";
      const [x, y] = P(o.x, o.y);
      const lost = !o.visible;
      r.g.setAttribute("transform", `translate(${x.toFixed(1)},${y.toFixed(1)})`);
      r.body.setAttribute("transform", `rotate(${(-o.theta * 180 / Math.PI).toFixed(1)})`);
      r.g.classList.toggle("sel", n === sel);
      r.g.classList.toggle("lost", lost);
      r.g.classList.toggle("stopped", !!status.health.estop);
      r.g.classList.toggle("off", !(cfg.robots.find(rc => rc.name === n) || {}).enabled);
      const busy = (c.status || "").startsWith("calibration") || (c.status || "").startsWith("identification");
      const label = lost ? `${n} · lost ${o.age != null ? o.age.toFixed(1) + " s" : ""}` : busy ? `${n} · ${c.status.split(" ")[0]}` : n;
      r.chipText.textContent = label;
      r.g.setAttribute("aria-label", `${n}${lost ? ", lost" : ""}. Select`);
      const tw = label.length * 6.6 + 12;
      r.chipBg.setAttribute("x", 16); r.chipBg.setAttribute("y", -27); r.chipBg.setAttribute("width", tw);
      r.chipText.setAttribute("x", 22); r.chipText.setAttribute("y", -14);

      // the next move, written once: goal (target cross) or requested heading (dashed arrow)
      const goal = o.goal || (c.goal ? { ...c.goal } : null);
      const note = n === sel;
      if (note && goal && goal.x !== undefined) {
        const [gx, gy] = P(goal.x, goal.y);
        gn.append(el("line", { x1: x, y1: y, x2: gx, y2: gy, class: "move" + (note ? " sel" : "") }),
          el("path", { d: `M${gx - 7},${gy}h14M${gx},${gy - 7}v14`, class: "target" + (note ? " sel" : "") }));
        if (note && goal.logical) gn.append(el("text", { x: gx + 10, y: gy - 9, class: "movelabel" }, `→ (${goal.logical.x.toFixed(0)}, ${goal.logical.y.toFixed(0)})`));
      } else if (note && c.request && !c.request.stop && Math.abs(c.request.speed) > 1e-4 && !lost) {
        const a = c.request.heading, L = 54;
        const ex = x + Math.cos(a) * L, ey = y - Math.sin(a) * L;
        gn.append(el("line", { x1: x, y1: y, x2: ex, y2: ey, class: "move sel" }),
          el("path", { d: arrowHead(ex, ey, Math.atan2(ey - y, ex - x)), class: "arrowhead" }));
        const M = status.world.physical_to_logical, k = M ? Math.hypot(M[0][0], M[1][0]) : 1;
        gn.append(el("text", { x: ex + 6, y: ey + 4, class: "movelabel" }, `${(c.request.speed * k).toFixed(1)} u/s · heading ${fmtHeading(status, a)}${unit}`));
      }
    }
    // keep the selection drawn on top
    const s = robots.get(sel); if (s) s.g.parentNode.append(s.g);
  }
  function fmtHeading(status, a) {
    // physical heading (rad, ccw) -> GAMA heading, from the logical matrix
    const M = status.world.physical_to_logical; if (!M) return (a * 180 / Math.PI).toFixed(0);
    const dx = M[0][0] * Math.cos(a) + M[0][1] * Math.sin(a), dy = M[1][0] * Math.cos(a) + M[1][1] * Math.sin(a);
    const h = Math.atan2(dy, dx);
    return status.world.logical.heading_unit === "deg" ? ((h * 180 / Math.PI + 360) % 360).toFixed(0) : h.toFixed(2);
  }
  function arrowHead(x, y, ang) {
    const s = 8, a1 = ang + Math.PI * 0.85, a2 = ang - Math.PI * 0.85;
    return `M${x + Math.cos(a1) * s},${y + Math.sin(a1) * s}L${x},${y}L${x + Math.cos(a2) * s},${y + Math.sin(a2) * s}`;
  }
  function focusRobot(name) { const r = robots.get(name); if (r) r.g.focus(); }
  return { init, update, setPicking, focusRobot, invalidate: () => { staticKey = ""; } };
})();
