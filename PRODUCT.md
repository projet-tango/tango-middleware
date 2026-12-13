# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **Today:** mostly the TANGO team (Arthur Brugière, Baptiste Lesquoy), who build, debug and run the bench.
- **Target:** anyone who wants to make a GAMA simulation tangible. These are **modellers, not roboticists**:
  they know agent-based modelling and GAMA, and should not need to know ROS 2, control theory or camera
  calibration to get a fleet moving.
- **Main situation: demos.** A large part of the use is running live demonstrations (lab visits, workshops,
  GAMA Days) in front of an audience: setting up the field and camera, calibrating robots, starting the GAMA
  model, and reacting fast when something goes wrong (robot lost, tag not seen, emergency stop).

## Product Purpose

The Tango middleware links a GAMA simulation (the logical world) to real robots on a physical field (the
physical world), over ROS 2. A camera films the field; AprilTags delimit the world and identify each robot;
the middleware publishes the robots' measured poses to GAMA, and turns GAMA's requests (speed + heading, go
to a point, place the robots) into commands for each robot through a controller and the robot's own
calibration. Its web interface is where the whole setup is configured, checked, calibrated and driven.

Success: a modeller with a laptop, a phone and a few cheap differential robots gets from an empty floor to a
running tangible simulation without hand-tuning anything, and can run that demo reliably in front of people.

## Positioning

Part of TANGO (Tangible Interface through GAMA Orchestration), an exploratory UMMISCO 2026 research project:
instead of projecting agents onto a mock-up, the agents are real moving robots. The middleware's distinct
mechanism is **externalised perception with zero-configuration deployment**: robots are "dumb" executors
(open loop, no odometry trusted), a single camera at any position (no fixed height or vertical view) gives
the truth, the camera-to-field transform is recovered automatically from boundary tags, and each robot's
behaviour (gains, dead zones, wheel base, imbalance, inverted wheel) is measured automatically rather than
tuned by hand. Any differential robot that applies raw wheel commands can be plugged in and calibrated the
same way.

## Operating Context

- Runs on the user's PC (Linux, Windows or macOS), usually next to GAMA; the web UI is served locally on
  port 8080. Started by hand or installed as a boot service.
- Camera: USB, IP stream, video file, or an Android phone running the Tango Camera app (an iPhone through a
  web page, `mobile.html`); a synthetic camera with simulated robots allows everything without hardware.
- Robots: small differential robots on Wi-Fi (reference hardware: 3D-printed chassis, Raspberry Pi Zero 2 W;
  also AlphaBot2, TurtleBot3), each in its own ROS 2 namespace.
- Physical field: an arbitrary floor area delimited by printed AprilTags (reference demo: 1.5 m × 1.5 m,
  4 corner tags, 3 robots).
- Workflow, mirrored by the UI's **Start** checklist: field & tags → camera → world & GAMA frame → robots →
  calibration → manual driving → GAMA run. The setup manual in `docs/` follows the same order.
- Live conditions: lighting, glare, a bumped camera, flat batteries and lost tags are normal during demos;
  the setup checks and safety stops exist for that.

## Capabilities and Constraints

- Web UI tabs: Start, Dashboard, Camera & detection, World & GAMA, Robots, Controllers (code editor,
  hot-reloaded plugins), Deployment (discovery, identification), Network (ROS graph), System (logs, service).
- Safety: global emergency stop (UI and `/tango/estop`), stop on lost tag, expired request, out of bounds.
- Automatic calibration procedures per robot (`wheels`, `heading_offset`, `linear`, `angular`, `full`);
  placement of robots at their home positions; go-to goals.
- Setup checks: frame rate, brightness, tag detection rate, contrast, glare, sharpness, flicker, motion blur.
- ROS 2 with standard messages only; loopback bus without ROS. Python (FastAPI) backend; the front end is
  plain static HTML/CSS/JS in `tango_mw/web/static/` (no build step).
- Terminology: *physical* frame (metres, y up, counter-clockwise) vs *logical* / GAMA frame; *request*,
  *controller*, *body command*, *raw command*, *calibration*, *boundary tags*, *robot tags*, *home*.
- Undecided: distribution beyond the team (packaging, licence wording), multi-language UI.

## Brand Commitments

- **Related to the TANGO project site** (`../tango-projet.github.io`), **not a copy of it.** The middleware
  is a tool with its own interface; the link to the project must be visible, mainly through:
  - **the logo** (binding): `tango-projet.github.io/assets/Logo-TANGO.svg`, `logo-tango-lead.svg`,
    `logo-tango-figures.svg`, `logo-tango-figures-light.svg`, `logo-tango-square.svg`,
    `logo-tango-square-inverted.svg` (logo by Eloi Landes, to be credited);
  - **Confirmed for the redesign:** keep the official TANGO logo in its supplied black/white variants.
    The middleware's existing `DESIGN.md` describes the interface being replaced, not an external brand
    authority. Its beige palette and `#E63329` accent are not constraints for the new interface, and the
    latter must not be presented as an official TANGO brand colour.
  - **Redesign feedback:** the first inventory/workshop/map concepts were rejected as dull, generic and
    overloaded. Derive the new interface from the official logo's strong black/white contrast and clear,
    rounded silhouettes. Do not just recolour the old multi-panel compositions. The primary experience is
    a control dashboard and a guided setup for non-experts: a clear next action, a dominant image,
    contextual controls and an immediate visible result. Accessibility must preserve every option and
    precise values: use sliders with numeric entry, meaningful units and explained trade-offs where
    appropriate, rather than replacing continuous settings with coarse short/long presets. Good defaults
    are starting points; the user can inspect and tune them. Organise information without removing control.
- Name: **TANGO** / Tango middleware. Institutional context: UMMISCO 2026 incentive programme, IRD, ACROSS
  Lab (Hanoi), IRIT, GAMA platform.
- Language: **English** for the UI, docs and messages.
- Voice (from the site and docs): plain, concrete, didactic; explains *why* in one sentence; no jargon a
  modeller would not know without a gloss.

## Evidence on Hand

- Setup manual with real screenshots: `docs/` (`docs/images/*.png`, taken with the synthetic camera),
  architecture and field diagrams (`docs/images/architecture.svg`, `field-layout.svg`).
- Example GAMA model driving robots through the middleware: `docs/gama/tango_demo.gaml`; example config
  `docs/examples/config-3-robots.yaml`.
- Project site content (concept, roadmap, team, publication hal-05880296v1 at GAMA Days 2026) and the
  reference case study, a robot convoy reproducing traffic-jam propagation: `assets/convoi_stable.gif`,
  `assets/convoi_instable.gif` in the site repo.
- Absent, not to be fabricated: user counts, external labs using it, performance benchmarks, testimonials.

## Product Principles

1. **Modellers first.** Every screen should be usable by someone who knows GAMA but not robotics: explain
   each setting in context, give a useful default, show its value and effect, and support precise adjustment.
   Every option remains available; organise by task rather than withholding settings from novices.
2. **Demo-proof.** The state of the bench (camera, tags, robots, GAMA link) must be readable at a glance,
   problems must name their fix, and stopping everything must always be one action away.
3. **Measured, not assumed.** Calibration, camera placement and robot behaviour are recovered from what the
   camera sees; the UI shows the measurement and its quality rather than asking for magic numbers.
   A repeatable robustness trial belongs to the setup itself: move an identified tag at a controlled or
   measured speed, record losses and recovery times alongside processing cost, then compare settings.
   Save the trial protocol, settings and results with the installation. Synthetic trials verify behaviour
   but cannot validate real camera exposure, lighting or motion blur.
  Performance feedback starts as soon as any video source is connected, for every robot model. A final
  recognition/performance stage brings global detection, local decoding, KLT and camera adjustments into
  one measured workspace. Distinguish incoming video, processed frames, full-image rediscovery and fresh
  robot positions; the configured camera FPS and interface preview rate are not tracking performance.
4. **Open and generic.** Any GAMA model, any differential robot, any camera: the interface exposes the
   mechanisms (topics, controllers, calibration) so researchers can extend them, not a closed product.
5. **Recognisably TANGO.** The tool belongs to the same project as the site and the paper: the logo and a few
   shared reminders say so, while the interface stays designed for its own job.
