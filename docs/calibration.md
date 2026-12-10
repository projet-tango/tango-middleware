---
title: 4. Calibration
nav_order: 5
---

# 4. Calibration
{: .no_toc }

1. TOC
{:toc}

## Why

GAMA asks for speeds in GAMA units per second and headings in degrees; a robot receives a raw command
(`Twist` linear / angular). Between the two, every robot is a bit different: motors, wheels, battery,
a tag stuck slightly askew. The calibration **measures** each robot with the camera and corrects for it:

| Measured | Meaning |
|---|---|
| `heading_offset` | angle between the tag's FRONT arrow and the direction the robot really drives |
| `linear_gain`, `linear_deadband` | raw command per m/s, and the smallest command that makes it move |
| `drift_per_meter` | how much it curves when asked to drive straight (compensated afterwards) |
| `angular_gain`, `angular_deadband` | same for rotation (or the effective wheel base for a `wheels` output) |
| `invert_left`, `invert_right`, `right_wheel_scale` | `wheels` output: a wheel wired backwards, and how much stronger one wheel is than the other |
| `wheel_turn_deadband` | `wheels` output: the smallest command that turns the robot in place (more than to drive straight) |

## How

For each robot, one at a time, with **at least 50 cm of free floor around it** inside the field:

1. Open the **Calibration** panel (or click the robot on the scene, then **Calibrate**), pick the robot,
   leave the procedure on **Full calibration**, and click **Calibrate**.
2. The robot drives forward and backward at a few speeds, then turns both ways (about a minute). The
   charts fill in as it goes: each dot is one measured run.

   ![Calibration running](images/calibration-running.png)

3. When it ends, the results are applied and saved: *Last run finished and applied*. The checklist's
   *Robots calibrated* step counts calibrated robots.

The calibration stops by itself if the tag is lost, if the robot leaves the field, or on **Stop all**.
If it reports *the robot did not move*, raise `forward_raw` / the levels in *Procedure options (JSON)*;
if it reports a reversed direction, tick `invert_linear` / `invert_angular` in the robot's *Calibration
values* (Robots panel). The *Calibration log* fold has every measurement.

### Reading the charts

![Calibration done](images/calibration-done.png)

- **Forward speed for each command** and **Turn rate for each command**: one dot per measured run, the
  speed the camera measured for a raw command. The red line is the model the middleware now uses; the
  grey band is the **dead zone**, the commands too small to move the robot. The short line from each dot
  to the model is that run's error: the title says how good the fit is (*fit good: typical error 0.3
  mm/s, under 1 % of top speed*).
- **Path during the run**: where the robot went, to check it had room and drove straight.
- A sentence gives the **tag offset**: how much the tag is turned from the robot's front, corrected
  from then on.

The same charts are shown when the robot is selected on the scene, under *Calibration*. Below them,
**Tracking, last minute** compares what was asked with what the robot did (heading error, speed asked
and measured): the place to look when a robot drives badly during a run.

Test with **Drive by hand**: click the robot on the scene, open *Drive by hand*, set a speed of 5 and a
heading of 0 (east), and hold **Hold to drive**: the robot must go straight towards the right of the
field. Heading 270 = up, 90 = down, 180 = left.

## Start positions (home)

The demo starts by bringing every robot to its start position, so nobody has to place them precisely
by hand. In this scenario the GAMA model sends its own start positions (a row near the bottom, facing
up: GAMA (25, 80), (50, 80), (75, 80), heading 270). They are also stored as each robot's **home** in
the configuration, so you can use them without GAMA:

- **Setup** → *Place the robots* → **Send all robots home**: the robots go to their home **one after the
  other** (no collision between moving robots), turn to their final heading, and stop. **Send home** on
  a selected robot sends that one only.

![Placement in progress](images/placement-running.png)

![Robots at home](images/placement-done.png)

To set a home from the real world: drive or put the robot where it should start, select it on the scene,
then **Set home here**.

Placement settings (speed, tolerance, distance kept to other robots, timeout) are under
**Expert** → *System* → *Go to position*.

Next: [Running the demo](demo.md).
