---
title: 3. Configuration
nav_order: 4
---

# 3. Configuration
{: .no_toc }

1. TOC
{:toc}

The default interface now provides a [guided, resumable setup](guided-setup.md). Its settings apply live, with **Keep** and **Undo**. The panel names and screenshots below describe **Full controls** (`/tools`), where the existing Apply buttons remain available.

With the [example configuration](examples/config-3-robots.yaml) most of this is already done: this page
explains what each part means, and how to do it from scratch with the interface. Every form is a draft
until you **Apply** it (live) or **Apply and save** it (written to `config/config.yaml`).

## The field and the GAMA world

Everything about the field is in the **Setup** panel, below the checklist.

**Without typing anything** (recommended): **Setup** → *Field corners*: leave *Width* and *Height* empty
and click **Propose the corners**. The 4 tags closest to the image corners become the corners of the
field and of the GAMA world, and the size between their centres is estimated from the printed tag size
(the *Boundary* size of *Print tags*, 100 mm here: it must match the print). Check the proposal, click
**Use (draft)**, then **Apply and save**. Type a width and height only if you measured them.

![Field corners proposed from the tags seen](images/scan.png)

The column on the right then shows *Field: located* with the error in millimetres, and *Boundary tags:
4 of 4 seen*. The sentence at the top says *field located from 4 tags*.

Under **Setup** → *Field and GAMA world*, two folds hold the details:

- **Boundary tags**: one line per corner tag, with the position of its **centre** in metres (see the
  [table](hardware.md#the-field)). `homography mode` = `continuous` follows the tags on every frame;
  `locked` computes the camera ↔ floor mapping once and freezes it (more stable, and recomputed
  automatically if the camera gets bumped). **Locate the field again** recomputes it on demand.
- **GAMA world size and axes**: `width` = `height` = 100, `origin` = `top_left`, `heading unit` = `deg`.
  The square of tags becomes the whole GAMA world, and the scene is drawn in these units.

*Extra landmarks* (a fold under *Field corners*) adds more floor tags, measured by the camera itself:
useful for a big field, or for a second camera that does not see all four corners.

## The camera

**Camera** panel. While it is open, the scene shows the video large, with the detected tags drawn on it.
With the phone (see [Software setup](software.md#the-phone-tango-camera)):

| Quick setting | For this scenario |
|---|---|
| Resolution | 1280×960 (4:3) |
| FPS | 30 |
| Max exposure | 10 ms (or auto if the room is dim and the robots slow) |
| Focus | fixed (far) |
| Torch | off |

Check the live view: the 4 boundary tags must be visible with some margin, the field roughly centred.

### Framing: zoom and crop

The **Framing** section makes the field fill the image, so that every tag gets more pixels:

- **Zoom** (phone only): the phone's own zoom, 1× to 4×. Zoom until the field, with a margin, fills
  most of the image. Changing the zoom removes the crop.
- **Crop to the field** keeps only the field and a small margin around it: tags outside are ignored,
  and detection is faster. **Use the whole image** removes the crop. Crop again after moving the camera.

Positions do not change with a crop: the middleware works in the coordinates of the whole image.

### Robot tracking: detection or KLT

Under **Camera → Robot tracking**, choose **Detection every frame** (the default, existing detector)
or **KLT + periodic detection**, then **Apply** or **Apply and save**. The setting applies to all cameras;
each camera keeps its own tracking state. **Compare** runs both independently on the same images, while
only the selected mode supplies robot positions to control and GAMA. Leave Compare off for normal use:
running both costs extra CPU and can reduce the processing rate.

KLT follows feature points inside each configured robot tag between images, using forward/backward
checks and a robust geometric fit to move its four corners. It does not extrapolate a hidden robot's
position. Failed flow triggers local decoding near the last measured position. Accepted flow is also
checked by periodic local ID decoding, and expires if its identity cannot be decoded again in time.
Unknown tags are discovered by the periodic global search. Unassigned robots therefore still need a
global search before identification. Boundary tags are decoded locally every `redetect_interval` frames between global searches so the
field tracker can continue checking camera movement; they are never followed with KLT. The existing
`world.tag_hold` retains fixed field measurements between these checks. Image-quality diagnostics count
only attempted field checks, rather than treating deliberately skipped frames as failed detections.

The advanced **klt** settings default to:

| Setting | Default | Meaning |
|---|---|---|
| `global_interval` | 10 frames | Whole-image search, including lost and new robots |
| `redetect_interval` | 5 frames | Local ID decoding of tracked robot tags |
| `max_decode_age` | 0.5 s | Maximum time to accept flow without confirming the ID |
| `max_frame_gap` | 0.25 s | A longer frame gap discards flow and starts a global search |
| `fb_error` | 1 px | Maximum forward/backward point discrepancy |
| `min_points` | 6 | Minimum consistent points to accept a track |

Changing the mode, comparison setting, tag IDs, camera source, image dimensions or framing starts a fresh
measurement window. The diagnostics below the settings show the last 300 processed frames, separately
for each camera and pipeline:

- Mean and P95 processing time, plus the numbers of global and local searches. Timing includes grayscale
  conversion, optical flow, feature extraction and tag decoding; it excludes diagnostic aggregation,
  camera reception/decoding, pose conversion and rendering. Compare these costs with Compare enabled;
  disable it to measure the selected mode's actual processing rate without shadow work. Both pipelines
  process identical frames, but share CPU/cache and their execution order alternates.
- Per-robot coverage and visible-to-missing transitions. KLT coverage includes accepted optical flow,
  so increased coverage does not by itself establish correct tracking.
- Position/heading motion residuals in pixels/degrees: departure from the pose predicted by the preceding measured image
  velocity, over consecutive observations with frame gaps no greater than 0.25 s. Acceleration, turns,
  changing perspective, drift and measurement noise all contribute; this is not a pure jitter score.
- When Compare is on, shared observations, mean position/heading disagreement, and frames where only
  one mode found the robot. Neither pipeline is ground truth.

Diagnostics are also available as `vision` in `/api/cameras/status` and `/api/status` (`cameras`).
**Export measurements (JSON)** saves the current windows with their detector settings for later comparison.
The same download is available at `/api/vision/measurements`.
Robot publications include `observation_source` (`decoded`, `local`, `klt`, or `fused`) and `decode_age`
in seconds. A lost robot has no current observation source. A source/framing change or a long gap
discards optical-flow state. Physical validation is still needed: synthetic tests check known image
motion and loss/recovery behavior, not real-camera accuracy or a guaranteed speedup.

## The setup checks

The **Image quality** section of the Camera panel tells whether the image is good enough for reliable
tracking, measured **on the tags themselves**. Its summary is the *Image quality* step of the checklist.

![The image quality checks](images/setup-checks.png)

| If this is red | Do this |
|---|---|
| Tag contrast | more light, matte paper, darker print |
| Glare on tags | move or diffuse the light, matte paper |
| Tag size in the image | higher resolution, zoom, lower camera, bigger tags |
| Sharpness | fixed focus, less motion blur |
| Light level (phone) | more light, lower FPS, higher max exposure |
| Motion blur at full speed | more light and a shorter max exposure, or slower robots (`max_linear`) |
| Light flicker | max exposure 10 or 20 ms (50 Hz grid) |
| Boundary tags detected | a tag is hidden, too small, or reflects |
| Tag height correction | a robot's tag height is not set (see below) |

A red check also puts a mark on the **Camera** button of the rail, whatever panel is open.

## The robots

**Robots** panel: one form per robot. With the example configuration, robot1/2/3 already exist with tags
10/11/12 and their output on `auto`: the middleware sends `wheels` or `Twist`, as each robot's driver
listens on ROS.

![The Robots panel](images/robots-panel.png)

- **name** (= ROS namespace), **tag id**, **enabled** (a disabled robot is tracked but never driven),
  and its **output**: type and topic.
- **Tag height (cm)**: height of the robot's tag above the floor. Needed to correct the parallax (see
  [Camera at head height](hardware.md#camera-at-head-height)); a few mm off is fine.
- **Home position**: where the robot starts a GAMA run, in GAMA units. **Use current position** takes
  where the robot is now.
- **Controller**: how GAMA's *speed + heading* requests become commands; `heading_pid` suits
  differential robots.
- **Calibration values**: what the [calibration](calibration.md) measured, editable by hand.

Click a robot on the scene for its everyday actions: its state and position, **Go to a point**, **Send
home**, **Set home here**, **Stop this robot**, **Drive by hand**, and its calibration charts.

![A robot selected on the scene](images/robot-inspector.png)

### Safety stops

At the bottom of the Robots panel, three settings for every robot:

- **Stop when GAMA is silent for** (1 s): GAMA must resend its requests at least this often, otherwise
  the robot stops. Pausing GAMA thus stops the robots.
- **Stop when the tag is lost for** (0.5 s): the camera has not seen the robot's tag for this long.
- **Keep robots apart by** (0.15 m, centre to centre): a robot driven by GAMA never drives towards
  another robot closer than this. It can still turn or back away. 0 turns it off.

### Which tag is on which robot?

If you are not sure, **Setup** → *Robots and their tags* → **Identify all unassigned robots** (or
**Identify** per robot): the middleware turns each robot in place for a second through its ROS topic and
keeps the tag that rotated. **One robot per unknown tag** creates robots from the tags the camera sees.

### Robots found on ROS

The middleware watches the ROS network on its own, about once a second: a robot driver is a node
*subscribed* to `/<name>/wheels` (`Float64MultiArray`) or `/<name>/cmd_vel` (`Twist`), `<name>` being its
namespace. **Setup** → *Robots and their tags* → *On the ROS network* lists them live, with one line per
robot:

| Line | Meaning | Action |
|---|---|---|
| **listening** | the driver listens where the middleware sends commands | none |
| **new, not configured** | a driver runs, no robot of that name is configured | **Add and identify** creates the robot with the right output type and topic, then spins it to find its tag. **Add** only creates it; **Ignore** hides a namespace that is not a robot of this field |
| **listens on another topic / message type** | only for an output set by hand: e.g. the driver listens on `/robot2/wheels` while the robot sends `Twist` on `/robot2/cmd_vel` | **Follow the driver** puts the output back on `auto` |
| **no driver on ROS** | nobody listens on the robot's command topic | the line gives the command to run on the robot, with **Copy** |

A driver started without a namespace (`/cmd_vel`) is flagged in red: every robot would receive the same
commands. Restart it with `--ros-args -r __ns:=/robot1`. Mismatches, new robots and missing namespaces
also show as banners over the scene, and arrivals and departures go to the event line at the bottom.

A fresh deployment thus takes: start each robot's driver in its namespace, open Setup, **Add and
identify** each new robot. The `ros` section of the configuration tunes it: `discovery` (on by default),
`discovery_topics` (the last part of the topics to watch, `[cmd_vel, wheels]`) and `discovery_ignore`.

![Robots and their tags](images/assign.png)

### Are the robots listening?

The *Robots listening on ROS* step of the checklist counts the robots whose driver listens on their
command topic, and also reports drivers on another topic, new robots and drivers without a namespace. A
selected robot shows *On ROS: listening* and the node's name. If not, the robot's driver is not running,
has another namespace, or another `ROS_DOMAIN_ID`. **Expert** → *ROS network* lists the topics and nodes
the middleware sees.

![The Expert panel](images/expert.png)

Next: [Calibration](calibration.md).
