---
title: 5. Running the demo
nav_order: 6
---

# 5. Running the demo
{: .no_toc }

1. TOC
{:toc}

## Checklist

On the middleware's **Start** tab, every step should be green except the last one (GAMA is not
running yet):

1. Camera streaming — the phone is connected.
2. Boundary tags in view — all 4, small reprojection error.
3. Image quality — no red setup check.
4. Robots seen by the camera — 3/3.
5. Robots listening on ROS — 3/3 with a subscriber.
6. Robot tag heights (parallax) — every robot's tag height set (essential with a camera at head height).
7. Robots calibrated — 3/3.
8. Home positions set — optional (the demo model sends its own).

Keep the **EMERGENCY STOP** button (top right of every page) at hand: it stops every robot at once,
including during placement and calibration. Click it again to release.

## Run the GAMA model

Open [tango_demo.gaml](gama/tango_demo.gaml) in GAMA and run the **demo** experiment. What happens:

1. **Placement.** At start-up the model publishes on `/tango/requests`:

   ```json
   {"place": {"robot1": {"x": 25, "y": 80, "heading": 270},
              "robot2": {"x": 50, "y": 80, "heading": 270},
              "robot3": {"x": 75, "y": 80, "heading": 270}}}
   ```

   The middleware drives the robots there one after the other. GAMA follows their progress in
   `/tango/robots/state` (`goal.status`: `queued`, `moving`, `turning`, `arrived`) and shows each start
   position as a square. The *Phase* monitor shows `placing`.
2. **Run.** When the 3 robots have `arrived`, the phase becomes `running`: on every cycle (10 per second)
   GAMA reads where the robots really are, picks a waypoint for each, steers it away from the others, and
   publishes one request per robot:

   ```json
   {"requests": [{"robot": "robot1", "speed": 8.0, "heading": 135.0}, ...]}
   ```

   Speeds are in GAMA units per second (8 units/s ≈ 12 cm/s on a 1.5 m field), headings in GAMA degrees.
   The middleware's controller turns them into wheel commands, with each robot's calibration.

The dashboard shows the robots, what they were asked and the command sent to them:

![Demo running](images/demo-dashboard.png)

The model's two parameters (cruise speed, distance kept between robots) can be changed while it runs.

## Stopping

- **Pause or stop GAMA**: the requests stop, and after `safety.request_timeout` (1 s) every robot stops
  by itself.
- **Emergency stop** in the middleware, or publish `true` on `/tango/estop`.
- A robot also stops by itself if its tag is lost for 0.5 s, if the camera mapping is lost, or if it
  leaves the field (it can then only be driven back in).

To run again: stop the experiment, reload it: the placement starts over.

## Going further

- Change the behaviour in the `decide` reflex of the `tango_robot` species: anything that computes a
  speed and a heading per robot works.
- Send a robot to a precise point at any time, from GAMA:
  `{"robot": "robot2", "goto": {"x": 50, "y": 50, "heading": 0}}`.
- Use other robots: change their names in `robot_names`, their tags and outputs in the middleware.
- See [Talking to the middleware](reference.md) for every message and topic.

## A second model: a choreography for two robots

[choreography.gaml](gama/choreography.gaml) makes two robots dance a tango together. Run its
**choreography** experiment, with `robot1` as the leader and `robot2` as the follower (both can be
changed in the parameters). It needs the [ROS 2 plugin for GAMA](https://github.com/projet-tango/gama.plugin.ros).

- **GAMA writes the choreography.** The couple is one object: a centre that travels round the floor
  counter-clockwise (the *ronda*), an orientation, and a distance between the partners. A list of
  figures with their durations says how the couple moves:
  - *caminata*: the couple walks along the ronda;
  - *giro*: the partners turn around each other;
  - *ocho*: the follower draws a figure of eight while the leader marks time;
  - *pausa*: both partners stand still.
- **Each robot is an agent of the `ros_moving` skill.** Every step, `goto` aims it at its place. The
  skill reads the robot's pose from the middleware (`/tango/robots/<name>/pose`) and sends a velocity
  command back (`/tango/robots/<name>/cmd_vel`). No steering is written in the model.
- **The middleware does the exact control.** It turns each velocity command into wheel commands with
  the robot's calibration, checks with the camera that the robot really turns by what was asked, and
  stops a robot that GAMA no longer drives, whose tag is lost, or that leaves the field.
- **The middleware keeps the robots apart.** A robot never drives towards another one closer than
  *Keep robots apart by* (Robots panel, *Safety stops*; `safety.min_distance`, 0.15 m by default). It
  can still turn or back away.
- **A shared beat keeps them together.** The choreography's clock only runs while both robots are
  close to their places. If one lags (weaker wheels, a lost tag), the music slows down or waits, and
  *(the music waits)* shows on the floor.

At start-up the model reads the field's size from `/tango/world/state`, places the GAMA world on the
middleware's frame (`ros_world_frame`), and asks the middleware to bring both robots to their marks.

This is leader–follower formation control: a shared reference, one place per robot, a common clock.
The same scheme serves robots driving in convoy or carrying an object together. To change the dance,
edit the three lists `figures`, `durations` and `amounts` at the top of the model.
