---
title: 2. Software setup
nav_order: 3
---

# 2. Software setup
{: .no_toc }

1. TOC
{:toc}

## ROS 2 on every machine

The PC (middleware + GAMA) and the 3 robots talk over ROS 2. Use the same distribution where possible
(Humble or Jazzy) and, on **every** machine, the same domain:

```bash
export ROS_DOMAIN_ID=42          # Linux / macOS (add it to ~/.bashrc)
setx ROS_DOMAIN_ID 42            # Windows (new terminals)
```

Check from the PC that the robots are visible once they run: `ros2 topic list` must show
`/robot1/wheels` (or `/robot1/cmd_vel`, depending on the driver), and the same for robot2 and robot3.

## The robots

Each robot runs a ROS 2 driver, **namespaced** with its name, that listens either to
`std_msgs/Float64MultiArray [left, right]` on `/robotN/wheels` or to `geometry_msgs/Twist` on
`/robotN/cmd_vel`. The middleware finds out which one by itself (robot output `auto`, the default): there
is nothing to configure for it. For example:

- **TurtleBot3**: `ros2 launch turtlebot3_bringup robot.launch.py namespace:=robot1` (one per robot);
- **AlphaBot2** or another small robot without a ROS driver: the ROS plugin for GAMA ships
  `models/Recipes/ROS2/includes/alphabot2/alphabot2_wheels.py` in
  [gama.plugin.ros](https://github.com/projet-tango/gama.plugin.ros). It only applies
  `[left, right]` duty cycles received on `/robotN/wheels`; run it with `--ros-args -r __ns:=/robotN`,
  and the **full** calibration measures everything else. Adapt its few GPIO lines for
  another robot (`alphabot2_bridge.py`, next to it, is the older `cmd_vel` bridge calibrated by hand).
  To run the controller in GAMA instead, with the middleware only giving the pose, see the plugin's model
  `11 AlphaBot2 - controller in GAMA` (untick the robot's *enabled* box once calibrated);
- any robot whose topic or message differs: set the robot's **output** in the middleware by hand (topic
  template, `twist`, `wheels` = `Float64MultiArray [left, right]`, or `json`) instead of `auto`.

Once a driver runs, the middleware sees it: **Setup** → *On the ROS network* lists each one, adds the new
ones in one click with the right output, and flags a driver listening on another topic than the configured
one (see [Robots found on ROS](configuration.md#robots-found-on-ros)).

The robots do **not** need odometry, localisation or a map: the camera gives their position.

## The middleware

```bash
git clone https://github.com/projet-tango/tango-middleware.git
cd tango-middleware
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e .
source /opt/ros/jazzy/setup.bash                      # Windows: call C:\dev\ros2\local_setup.bat
mkdir -p config && cp docs/examples/config-3-robots.yaml config/config.yaml
python -m tango_mw run
```

Open **http://localhost:8080**. The [example configuration](examples/config-3-robots.yaml) already
describes this manual's scenario (field, robots, phone camera, GAMA world, ROS domain 42).

The interface opens on the scene. Open **Setup** in the left rail: its checklist shows what is left to
do, with a hint under each step that is not done yet.

![The Setup checklist on a fresh install](images/setup-todo.png)

Most settings are short forms with a sentence of explanation under each field. Settings that are rarely
needed are folded under **Advanced settings**. A change in a form is a draft until you choose: a bar
appears at the top with **Discard**, **Apply** (live, not written to disk) and **Apply and save**
(written to `config/config.yaml`).

### Start it automatically

Once everything works, make the middleware start with the PC and restart if it stops:

```bash
python -m tango_mw service install --ros-setup /opt/ros/jazzy/setup.bash
```

(systemd on Linux, a scheduled task at logon on Windows, launchd on macOS; `service status`,
`service uninstall`.) The phone reconnects on its own when the middleware restarts.

## The phone: Tango Camera

1. On the phone, download **tango-camera.apk** from the
   [Tango Camera releases](https://github.com/projet-tango/tango-camera-mobile/releases) (or the
   *Android APK* artifact of its GitHub Actions), open it and allow the installation.
2. In the middleware, open the **Camera** panel. The source is `mobile` (already set by the example
   configuration; otherwise click **Use a phone as camera**). The **Phone as camera** section shows a
   **pairing code** and a **QR code**.
3. Open **Tango Camera** on the phone, allow the camera and notifications. It finds the middleware by
   itself on the network: type the code, or tap **Scan QR code** and scan the code on the screen. Done: the code is
   remembered and the phone reconnects on its own from now on (Wi-Fi drop, middleware or phone restart).

<img src="images/phone-app.png" alt="Tango Camera app" width="320">

![The phone in the Camera panel](images/phone-card.png)

The **quick settings** are applied to the phone at once: resolution (prefer **1280×960, 4:3** for a
square field), frame rate, **max exposure** (10 ms limits the motion blur), focus (**fixed** avoids the
autofocus hunting), lens, torch. **Framing**, just above, sets the phone's **zoom** and can **crop** the
image to the field: see [Configuration](configuration.md#the-camera).

**Auto-start after a phone reboot**: in the app, tap **Allow opening at boot** and **Disable battery
optimization**. For a phone dedicated to this job, tick **Home screen mode**: Android then opens the app at
every boot.

> **iPhone**: no app to install. Scan the QR code with the iPhone Camera app, accept the
> self-signed certificate, tap **Start camera**. Keep the page in front (the browser stops the camera
> when the screen locks).

## GAMA and its ROS 2 plugin

1. Install [GAMA](https://gama-platform.org) (2026 release or later).
2. Install the ROS 2 plugin: follow the README of
   [projet-tango/gama.plugin.ros](https://github.com/projet-tango/gama.plugin.ros). Its example models
   then appear in the model library (*Recipes / ROS2*); run *01 Hello ROS* to check the plugin.
3. In GAMA, set the model's **ROS domain** parameter to the middleware's `ROS_DOMAIN_ID` (42). The GAMA plugin does not read the `ROS_DOMAIN_ID` environment variable: a model joins the domain given to `ros_node(name, domain)`, 0 otherwise.
4. Import the demo model: [docs/gama/tango_demo.gaml](gama/tango_demo.gaml) (copy it into a GAMA
   project). A second model, [choreography.gaml](gama/choreography.gaml), makes two robots dance
   together (see [Running the demo](demo.md#a-second-model-a-choreography-for-two-robots)).

Next: [Configuration](configuration.md).
