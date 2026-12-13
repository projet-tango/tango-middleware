---
title: Guided setup
nav_order: 3
---

# Set up an installation with live feedback

Open the middleware at `http://localhost:8080`. A project groups field geometry and tags, camera settings, robots and calibration, recognition settings, GAMA mapping and preparation progress. The start screen offers saved projects, import and creation. Opening or creating a project shows its field workspace, the next setup action and expandable settings beneath the field. Continue setup at any step. Loading a project stops robot commands before applying its configuration.

| Step | What to do | What to observe |
| --- | --- | --- |
| Project | Name the installation, create or import a project. | Saved installations and the current video. |
| Video sources | Add and connect every camera you plan to use. Install Tango Camera on Android and pair each phone with its source. | A recent image and observed processing rate for each enabled source. |
| Read tags | Present each printed tag to the selected camera and verify its ID. | A successful recorded read per ID; no reading is inferred from a checkbox. |
| Field | Print the existing AprilTag family, measure the field, scan tags and associate each corner in the image. | Corner assignments and whether the field transform is located. |
| Camera placement | Position the cameras and check the four corners on the GAMA plan. Open individual previews to adjust exposure, focus and framing. | Stable, intermittent or missing readings over four seconds of boundary checks. |
| Robots | Start ROS and the wheel driver, assign the tag, check forward and turning commands, calibrate if needed and record coverage. | Driver, tag and position checks. The plan marks the areas observed during the recording. |
| GAMA | Match ROS domain, names and coordinate mapping to the model. | Actual bus type, publishers and recent requests. |
| Recognition | Adjust detection or KLT; retune the camera and record trials. | Measured recognition cost, scene refresh, losses and interruption duration. |
| Run | Verify readiness, place robots and run the model. | Live positions, robot state and the persistent stop control. |

## Change, observe, keep

Controls apply to the running installation after a short debounce. Sliders and numeric fields edit the same exact value. Device drivers can clamp or ignore unsupported requests: always inspect the image and measured result. **All settings** retains the detailed configuration options.

The first edit freezes the previous configuration and any settled processing measurements. **Before / current** compares that reference with new measurements after they settle. **Save** and the step's **Continue** action save the current settings to the project. **Undo** restores the values you changed and retains unrelated calibration measurements.

Camera or recognition changes restart the performance window and interrupt an active trial, which is marked with the reason. Allow a few seconds for rates to settle. Changes to image rotation, mirroring, perspective or field geometry also require checking the transform again.

## Understand the rates

* **Requested FPS** is a camera request. It does not promise that rate will arrive or be processed.
* **Received FPS**, when a phone is connected, is measured at the receiver before recognition. Other sources explicitly report that an independent reception rate is unavailable.
* **Processed FPS** counts completed images over a rolling wall-clock window, including source waiting and decoding. **Analysis work** measures vision and tracking work after reading the image.
* **Fresh positions per robot** counts new observations, not retained last-known poses. Each robot also has an observation age. A **scene cycle** requires a fresh observation of every enabled robot; coverage and ages reveal incomplete or stale scenes.
* **Whole-image searches** and **local attempts** are observed rates. Frame-interval controls also show nominal time/rate estimates from settled processed FPS. Tracking failures and the decoding-age ceiling can trigger local checks earlier; an image-gap reset triggers a whole-image search; local attempts can include several robot tags per frame.
* Preview FPS and ROS publication rate are separate limits. Neither establishes fresh position throughput.

## Prepare an AlphaBot

The Robots step supplies the existing `alphabot2_wheels.py` driver and commands for native ROS or an existing Docker container. Set the ROS distribution, middleware domain and robot namespace. The container must already have the required ROS dependencies and GPIO access. Preparation checkboxes record your actions; they do not assert that hardware has passed a check. Verify the separate live driver and tag indicators before calibration or motion.

## Record robustness

Choose a tag assigned to a configured robot, the camera and a duration. Record a stationary trial to measure position spread, move the tag manually, or use the controlled robot-motion protocol when its prerequisites pass. The controlled protocol uses the existing calibrated controller and a requested speed ceiling; actual speed is estimated from camera observations and may differ.

Enable **Compare both methods on the same images** to run detection and KLT in parallel; only the selected method drives robot poses. Comparison adds CPU load, so its total throughput is not the standalone throughput of either method. A loss is an observed-to-absent transition in processed frames. Reports include missing-frame fraction, longest interruption, mean/p95 recognition time, processed-frame gaps and recorded settings. Retained robot positions are not fresh detections. Stationary spread is not absolute accuracy.

Compare repeatable movement, lighting and camera settings before drawing conclusions. Synthetic trials are explicitly marked and cannot establish gains on physical robots. Interrupted or truncated reports remain labelled. History is scoped to the project; download individual reports with settings and raw observations. Project exports contain configuration and preparation, while trial reports are downloaded separately. Local data lives beside the active config in the middleware data directory (`projects/` and `vision-trials/`).

**Full controls** remains available for controller code, charts, scene presentation and diagnostics. Stop all robots from either interface; Space triggers the workspace stop when focus is outside an input or button.

Printed tag readings are recorded per ID and family. The placement screen takes live measurements from each camera and excludes skipped checks and remembered corners. For robot coverage, move the selected robot through the nine areas on the field plan. The report counts areas with a position less than 250 ms old and interruptions while sampling the combined camera view. Its setup check applies to the recorded camera, field, tag and recognition configuration.
