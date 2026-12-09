"use strict";
// Small SVG charts for calibration and tracking. No dependency: every mark is drawn here,
// hairlines at 1 px, ink for measurements, Tango red for the fitted model.
const Charts = (() => {
  const NS = "http://www.w3.org/2000/svg";
  function el(tag, attrs = {}, text) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null) e.setAttribute(k, v);
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function niceStep(span, n = 4) {
    const raw = span / n, p = 10 ** Math.floor(Math.log10(raw)), m = raw / p;
    return (m < 1.5 ? 1 : m < 3.5 ? 2 : m < 7.5 ? 5 : 10) * p;
  }
  function ticks(lo, hi, n = 4) {
    if (!(hi > lo)) { hi = lo + 1; }
    const s = niceStep(hi - lo, n), out = [];
    for (let v = Math.ceil(lo / s) * s; v <= hi + s * 1e-6; v += s) out.push(+v.toFixed(10));
    return out;
  }
  const fmtTick = v => v === 0 ? "0" : Math.abs(v) >= 10 ? v.toFixed(0) : Math.abs(v) >= 1 ? v.toFixed(1).replace(/\.0$/, "") : String(+v.toPrecision(2));

  // frame: axes, ticks, labels; returns scale functions and the svg
  function frame({ w = 320, h = 180, x0, x1, y0, y1, xLabel, yLabel, title, yn = 4, pad = { l: 40, r: 10, t: 12, b: 30 } }) {
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart", role: "img", "aria-label": title || `${yLabel} against ${xLabel}` });
    const X = v => pad.l + (v - x0) / (x1 - x0) * (w - pad.l - pad.r);
    const Y = v => h - pad.b - (v - y0) / (y1 - y0) * (h - pad.t - pad.b);
    const g = el("g", { class: "axes" });
    for (const v of ticks(y0, y1, yn)) {
      g.append(el("line", { x1: pad.l, x2: w - pad.r, y1: Y(v), y2: Y(v), class: v === 0 ? "zero" : "grid" }));
      g.append(el("text", { x: pad.l - 5, y: Y(v) + 3.5, class: "tick", "text-anchor": "end" }, fmtTick(v)));
    }
    for (const v of ticks(x0, x1, 5)) {
      g.append(el("line", { x1: X(v), x2: X(v), y1: h - pad.b, y2: h - pad.b + 3, class: "axis" }));
      g.append(el("text", { x: X(v), y: h - pad.b + 14, class: "tick", "text-anchor": "middle" }, fmtTick(v)));
      if (v === 0) g.append(el("line", { x1: X(0), x2: X(0), y1: pad.t, y2: h - pad.b, class: "zero" }));
    }
    g.append(el("line", { x1: pad.l, x2: w - pad.r, y1: h - pad.b, y2: h - pad.b, class: "axis" }));
    if (xLabel) g.append(el("text", { x: w - pad.r, y: h - 3, class: "label", "text-anchor": "end" }, xLabel));
    if (yLabel) g.append(el("text", { x: pad.l, y: pad.t - 3, class: "label" }, yLabel));
    svg.append(g);
    return { svg, X, Y, w, h, pad };
  }

  // measured points (signed command -> signed response) with the fitted line, mirrored for both directions
  function fit({ points = [], fit = null, model = null, xLabel, yLabel, title, w, h, xMax }) {
    const xs = points.map(p => Math.abs(p.x)), ys = points.map(p => Math.abs(p.y));
    const xm = Math.max(xMax || 0, ...xs, 0.1) * 1.08;
    let ym = Math.max(...ys, 0.01);
    const f = fit ? (u => Math.max(0, fit.k * u + fit.b)) : model;
    if (f) ym = Math.max(ym, f(xm));
    ym *= 1.12;
    const c = frame({ w, h, x0: -xm, x1: xm, y0: -ym, y1: ym, xLabel, yLabel, title });
    const dead = fit ? fit.deadband : null;
    if (dead && dead > 0) c.svg.append(el("rect", { x: c.X(-dead), y: c.Y(ym), width: c.X(dead) - c.X(-dead), height: c.Y(-ym) - c.Y(ym), class: "deadzone" },),
      el("text", { x: c.X(-dead) + 4, y: c.Y(ym) + 11, class: "tick", "text-anchor": "start" }, "dead zone"));
    if (f) {
      for (const s of [1, -1]) {
        const pts = [];
        for (let i = 0; i <= 40; i++) { const u = xm * i / 40; pts.push(`${c.X(s * u).toFixed(1)},${c.Y(s * f(u)).toFixed(1)}`); }
        c.svg.append(el("polyline", { points: pts.join(" "), class: fit ? "model" : "model dashed" }));
      }
    }
    for (const p of points) {
      const cx = c.X(p.x), cy = c.Y(p.y);
      if (fit) c.svg.append(el("line", { x1: cx, x2: cx, y1: cy, y2: c.Y(Math.sign(p.x) * f(Math.abs(p.x))), class: "resid" }));
      const dot = el("circle", { cx, cy, r: 3.2, class: p.used === false ? "pt off" : "pt" });
      dot.append(el("title", {}, `command ${p.x.toFixed(2)} → ${p.y.toFixed(3)}${p.used === false ? " (no motion, not used)" : ""}`));
      c.svg.append(dot);
    }
    return c.svg;
  }

  // residuals: one bar per measurement, against a zero line
  function residuals({ values = [], unit = "", title, w = 320, h = 72 }) {
    const m = Math.max(...values.map(Math.abs), 1e-4) * 1.2;
    const c = frame({ w, h, x0: 0, x1: Math.max(values.length, 1), y0: -m, y1: m, yn: 2, title: title || "Error of each measurement", pad: { l: 40, r: 10, t: 18, b: 6 } });
    c.svg.querySelectorAll(".tick").forEach((t, i) => { if (t.getAttribute("text-anchor") === "middle") t.remove(); });
    const bw = (c.X(1) - c.X(0)) * 0.5;
    values.forEach((v, i) => {
      const x = c.X(i + 0.5);
      c.svg.append(el("rect", { x: x - bw / 2, y: Math.min(c.Y(v), c.Y(0)), width: bw, height: Math.abs(c.Y(v) - c.Y(0)), class: "bar" }));
    });
    c.svg.append(el("text", { x: c.pad.l, y: 11, class: "label" }, `error of each measurement${unit ? " (" + unit + ")" : ""}`));
    return c.svg;
  }

  // time series with gaps where the robot was not seen
  function series({ t = [], lines = [], yLabel, title, w = 320, h = 140, symmetric = false, band = null }) {
    const all = lines.flatMap(l => l.values.filter(v => v !== null && Number.isFinite(v)));
    let lo = Math.min(...all, 0), hi = Math.max(...all, 0);
    if (symmetric) { const m = Math.max(Math.abs(lo), Math.abs(hi), band || 0, 1e-3); lo = -m; hi = m; }
    if (hi - lo < 1e-6) { hi = lo + 1; }
    const pad = (hi - lo) * 0.1; lo -= symmetric ? 0 : pad; hi += pad;
    const t0 = Math.min(...t, -10);
    const c = frame({ w, h, x0: t0, x1: 0, y0: lo, y1: hi, xLabel: "seconds ago", yLabel, title });
    if (band) c.svg.append(el("rect", { x: c.X(t0), width: c.X(0) - c.X(t0), y: c.Y(band), height: c.Y(-band) - c.Y(band), class: "okband" }));
    for (const l of lines) {
      let d = "", pen = false;
      l.values.forEach((v, i) => {
        if (v === null || !Number.isFinite(v)) { pen = false; return; }
        d += `${pen ? "L" : "M"}${c.X(t[i]).toFixed(1)},${c.Y(v).toFixed(1)}`; pen = true;
      });
      c.svg.append(el("path", { d, class: "line " + (l.cls || "") }));
    }
    let lx = c.pad.l + 4;
    for (const l of lines) {
      if (!l.label) continue;
      c.svg.append(el("line", { x1: lx, x2: lx + 14, y1: c.h - 4, y2: c.h - 4, class: "line " + (l.cls || "") }));
      const tx = el("text", { x: lx + 18, y: c.h - 1, class: "tick" }, l.label); c.svg.append(tx);
      lx += 30 + l.label.length * 5.6;
    }
    return c.svg;
  }

  // the robot's path during the run, in metres (y up)
  function path({ track = [], title = "Path during the run", w = 320, h = 200 }) {
    const xs = track.map(p => p[0]), ys = track.map(p => p[1]);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
    const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 0.1) * 0.6;
    const ar = (w - 50) / (h - 42);
    const c = frame({ w, h, x0: cx - span * ar, x1: cx + span * ar, y0: cy - span, y1: cy + span, xLabel: "x (m)", yLabel: "y (m)", title });
    if (track.length) {
      c.svg.append(el("polyline", { points: track.map(p => `${c.X(p[0]).toFixed(1)},${c.Y(p[1]).toFixed(1)}`).join(" "), class: "line ink" }));
      const [a, b] = [track[0], track[track.length - 1]];
      c.svg.append(el("circle", { cx: c.X(a[0]), cy: c.Y(a[1]), r: 3.5, class: "pt" }), el("circle", { cx: c.X(b[0]), cy: c.Y(b[1]), r: 4.5, class: "end" }));
    }
    return c.svg;
  }

  // two horizontal bars, left and right wheel rates
  function wheels({ rates = {}, scale, w = 320, h = 86 }) {
    const L = Math.abs(rates.left ?? 0), R = Math.abs(rates.right ?? 0), m = Math.max(L, R, 0.1) * 1.15;
    const svg = el("svg", { viewBox: `0 0 ${w} ${h}`, class: "chart", role: "img", "aria-label": "Rotation rate per wheel" });
    const bx = 56, bw = w - bx - 70;
    [["Left", L, 14], ["Right", R, 44]].forEach(([name, v, y]) => {
      svg.append(el("text", { x: 0, y: y + 12, class: "label" }, name),
        el("rect", { x: bx, y, width: bw, height: 18, class: "track" }),
        el("rect", { x: bx, y, width: bw * v / m, height: 18, class: "bar" }),
        el("text", { x: bx + bw + 6, y: y + 13, class: "tick" }, `${v.toFixed(2)} rad/s`));
    });
    if (scale) svg.append(el("text", { x: 0, y: h - 2, class: "tick" }, `Right wheel command × ${scale.toFixed(2)} to match the left one`));
    return svg;
  }

  return { fit, residuals, series, path, wheels, el };
})();
