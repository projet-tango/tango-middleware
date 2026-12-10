---
version: 1
slug: "tango-mw-web-static-index-html"
primary_target: "tango_mw/web/static/index.html"
related_targets: ["tango_mw/web/static/app.js","tango_mw/web/static/style.css"]
---

# Middleware web UI (tango_mw/web/static)

Scope: the whole operator web app of the Tango middleware. Mode: Operate.

Audience: GAMA modellers (not roboticists), TANGO team first; live demos, sometimes projected (Present mode), often operator-only on a laptop.
Job: set up a field, check robots are seen and calibrated, drive or hand them to GAMA, stop them safely.
Constraints: plain static HTML/CSS/JS, no build step; English UI; demo safety first (sticky E-STOP with deliberate release, lost robot announced, no alert()).
Content to add: calibration measurements (points, fit, residuals) and tracking history (pose jitter, heading requested vs measured) exposed by the API for charts.

## Direction contract

THESIS: The scene is the app. One quiet floor plan fills the centre and every task (setup, robots, calibration, camera, expert settings) opens from it as a side inspector or drawer; it refuses the category's tab-per-subsystem console and its dark fleet-map dashboard.

OWN-WORLD: Floor Notation, pared. Bone #F3EFE6 ground, borderless white panels, ink #141414, graphite #6B6B6B, Tango red #E63329 only for the selected robot and the active item, danger #B3261E only for E-STOP. 1px hairlines; state by line weight and dash before colour. Bricolage Grotesque for numerals and the wordmark, Geist for UI, Geist Mono for coordinates.

STORY: A modeller opens the page, reads one status sentence, sees the field and its robots, clicks a robot to read, drive, send home or calibrate it, opens charts to see calibration error, and can stop everything from anywhere.

FIRST VIEWPORT: Sticky top bar (TANGO mark, status sentence, Setup/Run/Present switch, E-STOP right). Slim left rail. Field plan at full height centre with layer bar (Plan, Video, Trails off, GAMA grid) and video PiP. Inspector right (~300px) for the selection. One-line event strip at the bottom.

FORM: Floor Notation, refined; position 5 of the grounded list, chosen in round 2 after a steer; seed:baafbf63cf3fd2b5. Signature: only the selected robot is annotated, ringed in red with one notation mark for its next move (dashed arrow, target cross, label); registration crosshairs at the four boundary tags. Raises: standard console clarity (canon), corner registration marks (design annual), red ring under the eye (star atlas), state by weight and dash (emission-line rail).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

## Unresolved
- GAMA y axis points down: the plan must follow GAMA's frame (sketches drew y up).
