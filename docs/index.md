---
title: Home
nav_order: 1
---

# Tango setup manual

Tango lets a **GAMA** simulation drive **real robots**. A camera above the floor follows the robots
thanks to the AprilTags stuck on them; the **Tango middleware** turns what the camera sees into GAMA
coordinates, and turns GAMA's orders (go at this speed, in this direction, or go to this point) into
commands for each robot over **ROS 2**.

This manual walks through a complete, concrete setup from scratch:

- a **square field of 1.5 m × 1.5 m**, delimited by **4 tags laid on the floor**;
- **3 differential robots** (two driven wheels, e.g. TurtleBot3, AlphaBot2…), each with a **tag on top**;
- an **Android phone** as the camera, running the **Tango Camera** app, above the field;
- a **GAMA model** that first brings the robots to their start positions, then makes them wander
  around the field while keeping away from each other.

![Architecture](images/architecture.svg)

## What you need

| | |
|---|---|
| A PC (Linux, Windows or macOS) | runs the middleware and, usually, GAMA |
| ROS 2 (Humble, Jazzy…) | on the PC and on the robots, same `ROS_DOMAIN_ID` |
| 3 differential robots | each with a ROS 2 driver on `/robotN/wheels` or `/robotN/cmd_vel` (AlphaBot2: `alphabot2_wheels.py`) |
| An Android phone (Android 7+) | the camera. An iPhone also works through a web page |
| A phone holder | a mic stand, a tripod with an arm, or a clamp on a shelf, ~1.8 m above the floor |
| A printer, A4 paper (matte if possible), scissors, tape | for the tags |
| A tape measure | to place the corner tags |
| A Wi-Fi network | the phone, the PC and the robots on the same network |

## The steps

1. [Hardware setup](hardware.md): the field, printing and laying the tags, the robots, the phone holder, the light.
2. [Software setup](software.md): the middleware, ROS 2, the phone app, GAMA and its ROS plugin.
3. [Configuration](configuration.md): the field, the camera, the robots, the setup checks.
4. [Calibration](calibration.md): measure each robot, choose its start position.
5. [Running the demo](demo.md): the GAMA model, placement, the run, stopping safely.
6. [Talking to the middleware](reference.md): requests, go-to, placement, topics — to write your own models.
7. [Troubleshooting](troubleshooting.md).

## The interface in one minute

The middleware's web interface (http://localhost:8080) is built around the **scene**: a top view of
the field in GAMA coordinates, with the robots, their targets and the live camera image in the corner.
Everything else opens beside it, so the robots stay in sight whatever you do.

![The interface while GAMA drives three robots](images/interface.png)

- **The sentence at the top** says how things are, in plain words: *Running · 3/3 robots seen · field
  located from 4 tags · 29 fps · GAMA running*.
- **Stop all** (top right, or the **Space** key) stops every robot at once. To let them move again,
  press and hold it for one second.
- **The rail on the left** opens the panels: **Setup** (the checklist, the field, the tags), **Robots**,
  **Calibration**, **Camera**, **Expert** (ROS network, controllers, system settings, log). **Esc**
  closes a panel.
- **The column on the right** lists the robots and the field. Click a robot, on the scene or in the
  list, to see its details, drive it, send it home or see its calibration.
- **Three modes**: *Setup* keeps the checklist open beside the scene, *Run* shows the scene with the
  selected robot, *Present* shows the scene alone, large, for a projector.

The **Setup** panel follows the same order as this manual: each step of its checklist turns green on its
own when it is done, and a click on a step opens the place where it is done.

![The Setup checklist once everything is ready](images/setup-panel.png)

> Everything can be tried without hardware first: run `python -m tango_mw run --camera synthetic`.
> The built-in simulator shows a virtual field with simulated robots that react to the commands.
> The screenshots of this manual were taken with it.
