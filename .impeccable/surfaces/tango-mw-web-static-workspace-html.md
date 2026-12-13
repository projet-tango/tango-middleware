---
version: 1
slug: "tango-mw-web-static-workspace-html"
primary_target: "tango_mw/web/static/workspace.html"
related_targets: ["tango_mw/web/static/workspace.js","tango_mw/web/static/workspace.css","tango_mw/web/static/tools.html","tango_mw/web/static/tools-theme.css"]
---

# Middleware web UI (tango_mw/web/static)

Scope: the whole operator web app of the Tango middleware. Mode: Operate.

Audience: GAMA modellers (not roboticists), TANGO team first; live demos, sometimes projected (Present mode), often operator-only on a laptop.
Job: set up a field, check robots are seen and calibrated, drive or hand them to GAMA, stop them safely.
Constraints: plain static HTML/CSS/JS, no build step; English UI; demo safety first (sticky E-STOP with deliberate release, lost robot announced, no alert()).
Content to add: calibration measurements (points, fit, residuals) and tracking history (pose jitter, heading requested vs measured) exposed by the API for charts.

## Confirmed redesign brief

The user has rejected the incumbent direction below. It records the interface being replaced and is not
visual authority for the redesign. Preserve the official TANGO logo; do not infer a brand accent from the
old middleware or its DESIGN.md. The user narrowed the direction to Noir, blanc, formes franches or
Régler et comprendre. Implementation uses the latter's task/evidence structure and the confirmed
black/white logo identity; the reference sketch is `.impeccable/mocks/decision/tango-focus.html`.

- **Two connected experiences:** a resumable setup tunnel and a control dashboard. A project represents
  the complete installation: field and AprilTags, cameras, robots, calibrations and GAMA connection.
  Opening a saved project restores settings and the last visited step; live readiness is checked again.
- **Setup sequence:** create/open a project → place the field and tags → connect and adjust cameras →
  assign the field corners in an image → prepare and add robots one at a time → identify, calibrate and
  check motion → connect GAMA → tune recognition and performance → run. Stages remain directly accessible;
  returning never erases work. Performance feedback begins with the first video, before this final stage.
- **Each stage:** one plain-language goal, the relevant live evidence, one primary action and an explicit
  next step. Explain an unsuccessful check with a concrete recovery action. Every option remains
  accessible in its relevant context. Reduce overload through hierarchy and representation, not by
  removing values or replacing precise settings with coarse presets.
- **Camera interaction:** start with an image, then adjust it. Keep the preview visible while changing
  settings; distinguish a change being applied from its measured result. Show observed processing rate,
  processing time and detection/image checks, with requested device settings labelled separately.
  Support viewing all project cameras together. Allow comparing and reverting a setting before keeping
  it. Pair continuous controls with sliders, numeric entry, units and explicit endpoint trade-offs.
  Presets can offer starting points, never replace the available range. Automatic exposure/focus and
  other consequential automatic behaviour must be visible and explained. Distinguish an exposure limit
  from measured exposure; respect the capabilities and units of the selected camera.
- **Robot interaction:** AprilTags are the existing identity mechanism. Distinguish a visible tag, a
  listening ROS driver and a calibrated robot. Preparation must guide the AlphaBot wheel script, shared
  ROS domain and driver/container startup before asking a novice to run a motion test. Reuse existing
  discovery, identification, calibration and motion-check capabilities.
- **Run interaction:** show the actual installation state and the next useful repair when something is
  missing. Global stop stays available throughout setup and operation. Hardware simulation and
  illustrative measurements must be labelled explicitly; never present them as a real benchmark.
- **Robustness is part of setup:** after adjusting a setting, offer a repeatable motion trial before
  keeping it. Select a tag/robot, speed and duration. An instructed hand movement has measured speed;
  a robot trial has a commanded speed and separately measured speed. Never claim a controlled speed
  for unmeasured hand motion. Check camera/field/robot prerequisites and keep stop/cancel available.
  Report loss events, missed-frame fraction, longest interruption and recovery time, together with
  processing rate/time and stationary pose jitter when available. Count fresh observations separately
  from positions retained through a detection gap. Keep raw observations and the exact camera/detector
  settings with the trial, so detection and KLT can be compared under a recorded protocol. Results belong
  to the project and remain accessible from the dashboard. With no hardware, show an honest untested
  state and allow a labelled synthetic trial; it is not a real optical robustness result.
- **Recognition and performance:** a common stage for every robot model and video source, with the live
  image and measurements kept beside the controls. Tune image downsampling, backend/refinement, full
  processed-image detection frequency, local identity decoding, KLT and its quality/time bounds. Retune
  the selected camera in this same workspace, including resolution, requested FPS and supported exposure,
  focus, crop/zoom or encoding options. Keep automatic behaviour explicit. Show a measurement settling
  state after a change, retain the previous settings/result and allow reverting. A trial must not mix
  measurements from different settings without marking the change or starting a new segment.
  Measure wall-clock throughput for all enabled cameras under the actual simultaneous workload. Separate
  received frames (where independently measurable), processed frames, recognition time, global-search
  rate and fresh position updates. Show missing measurements honestly. Derive expected global/local
  search intervals from observed processing throughput, label them estimates, and acknowledge earlier
  retries/time limits. Do not equate requested FPS, preview FPS or ROS publishing rate with perception.
  Do not sum camera FPS into a global refresh figure: report fresh per-robot update rates and the age of
  the oldest observation, then a scene-wide estimate only with its coverage/assumptions. Before robots
  are configured, source throughput still appears. Side-by-side detection/KLT comparison adds processing
  load, which must be visible when interpreting the scene-wide throughput.

## Direction contract

THESIS: Understand a setting by changing it beside its evidence, then test and keep the result. A resumable
project tunnel and a live control view replace the permanent drawer console.

OWN-WORLD: White and black from the official logo, clear rounded forms, pink for the current choice and
primary continuation. Geist controls and Bricolage headings; no beige, texture, hatching or technical costume.

STORY: Open an installation; place the field; connect cameras and robots; check GAMA; tune recognition;
run a recorded movement trial; compare measurements and keep or undo changes. All configuration stays reachable.

FIRST VIEWPORT: Compact logo/project/stop header; horizontal resumable steps; one task title; dominant real
video beside contextual controls. A compact cadence readout appears with the first source. On narrow screens
the controls follow the image in the same order.

FORM: Operate; `operate-b-exposure-record-zone-sheets`, seed:2eed400c7ab1e099. Signature: change → observe →
record → compare. Native sliders pair with exact numeric values and explained trade-offs. Motion is limited
to short state feedback, respects reduced motion, and never delays a task.

FINISH: Real API actions, saved projects/trials, stale/empty/error states and responsive interactions verified;
fresh finish review and documentation describe the actual built interface.

