"""Configuration model (pydantic) and YAML persistence.

Every tunable of the middleware lives here. The web UI edits this model,
the YAML file persists it, and the runtime components are rebuilt from it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# --------------------------------------------------------------------------- camera
class SyntheticConfig(_Model):
    """Virtual camera + kinematic simulator, used to test without hardware."""

    px_per_m: float = Field(400.0, description="Rendering resolution (pixels per metre)")
    perspective: float = Field(0.06, description="Simulated perspective distortion (0 = perfect top view)")
    noise_px: float = Field(0.0, description="Gaussian image noise (grey levels)")
    world_tag_size: float = Field(0.10, description="Side of the corner tags (m)")
    robot_tag_size: float = Field(0.08, description="Side of the robot tags (m)")
    randomize_dynamics: bool = Field(True, description="Random 'true' gains/offsets to test calibration")
    extra_robots: int = Field(0, ge=0, description="Simulated robots missing from the config (to practise scanning / identification)")
    view: Literal["top", "oblique"] = Field(
        "top", description="top: schematic view from above; oblique: a real pinhole camera placed below (default: head height in front of the field)")
    camera_x: Optional[float] = Field(None, description="oblique: camera ground point x (m), empty = centre of the field")
    camera_y: Optional[float] = Field(None, description="oblique: camera ground point y (m), empty = 0.8 m in front of the field")
    camera_height: float = Field(1.6, gt=0.1, description="oblique: camera height above the floor (m)")
    fov_deg: float = Field(70.0, gt=10, lt=170, description="oblique: horizontal field of view")
    image_width: int = Field(1280, ge=160, description="oblique: image width (px)")
    image_height: int = Field(960, ge=120, description="oblique: image height (px)")
    robot_tag_height: float = Field(0.0, ge=0, description="Height of the simulated robots' tags above the floor (m); seen with parallax in the oblique view")
    seed: int = 1


class MobileCameraConfig(_Model):
    """Phone used as the camera (source 'mobile'): the phone app pushes JPEG frames over WebSocket."""

    host: str = Field("0.0.0.0", description="Listen address of the phone receiver (separate from the web interface)")
    port: int = Field(47800, description="HTTP/WebSocket port of the Android app + UDP port for automatic discovery")
    https_port: Optional[int] = Field(
        47801, description="HTTPS port of the web camera page (iPhone/browser, self-signed certificate). Empty = disabled")
    require_code: bool = Field(True, description="Require the pairing code (recommended: otherwise any device on the network can send frames)")
    pairing_code: str = Field("", description="Pairing code (generated automatically when empty)")
    lens: Literal["back", "front"] = Field("back", description="Default camera direction when no specific camera is selected")
    camera_id: Optional[str] = Field(None, max_length=256, description="Specific camera exposed by the connected phone")
    jpeg_quality: int = Field(80, ge=30, le=100, description="JPEG quality sent by the phone")
    focus: Literal["auto", "infinity"] = Field("auto", description="infinity: fixed focus (avoids autofocus 'hunting')")
    exposure_compensation: int = Field(0, description="Exposure compensation (in steps, phone dependent)")
    torch: bool = Field(False, description="Keep the flash on")
    max_exposure_ms: Optional[float] = Field(
        None, gt=0, le=1000,
        description="Cap the exposure time (ms) to limit motion blur; the phone raises the ISO instead. "
                    "Empty = phone auto-exposure. Under mains lighting prefer 10 or 20 (50 Hz) / 8.3 or 16.7 (60 Hz) to avoid flicker")
    zoom: float = Field(1.0, gt=0, description="Phone camera zoom relative to its default view (1×), limited by the selected camera")
    stale_after: float = Field(3.0, gt=0, description="A phone that has sent no frame for (s) can be replaced by another one")


class CameraConfig(_Model):
    name: str = Field("main", description="Camera name (unique), shown in the interface")
    enabled: bool = Field(True, description="Additional cameras only: enable this view. The main camera always remains present.")
    source: str = Field(
        "mobile",
        description="Camera index (e.g. 0), video file path, URL (rtsp/http), 'mobile' (phone) or 'synthetic' "
        "(simulated camera and robots, to try the middleware without hardware: never a default)",
    )
    backend: Literal["auto", "dshow", "msmf", "v4l2", "avfoundation", "gstreamer", "ffmpeg"] = "auto"
    width: Optional[int] = 1280
    height: Optional[int] = 720
    fps: Optional[float] = 30.0
    fourcc: Optional[str] = Field(None, description="e.g. MJPG (often required for 1080p over USB)")
    exposure: Optional[float] = Field(None, description="Manual exposure (value depends on the driver)")
    autofocus: Optional[bool] = None
    rotate: Literal[0, 90, 180, 270] = 0
    flip: Literal["none", "horizontal", "vertical", "both"] = "none"
    crop: Optional[List[float]] = Field(
        None, description="Keep only this part of the image: [left, top, right, bottom] as fractions of the width and height "
                          "(after rotate/flip), e.g. [0.1, 0, 0.9, 1]. Empty = whole image. Tags outside are not seen")
    camera_matrix: Optional[List[List[float]]] = Field(None, description="3x3 intrinsics (optional, to correct lens distortion)")
    dist_coeffs: Optional[List[float]] = None
    synthetic: SyntheticConfig = SyntheticConfig()
    mobile: MobileCameraConfig = MobileCameraConfig()

    @field_validator("crop")
    @classmethod
    def _crop_ok(cls, v):
        if v is None:
            return v
        if len(v) != 4:
            raise ValueError("crop needs 4 values: left, top, right, bottom")
        l, t, r, b = (float(x) for x in v)
        if not (0.0 <= l < r <= 1.0 and 0.0 <= t < b <= 1.0) or r - l < 0.05 or b - t < 0.05:
            raise ValueError("crop: fractions between 0 and 1, left < right, top < bottom, at least 5 % wide and high")
        return [l, t, r, b]

    @property
    def is_mobile(self) -> bool:
        return self.source.strip().lower() == "mobile"


# --------------------------------------------------------------------------- detection
class KLTConfig(_Model):
    global_interval: int = Field(10, ge=2, le=300, description="Search the whole image every N frames (including new/lost tags)")
    redetect_interval: int = Field(5, ge=1, le=300, description="Decode tracked robot tags locally every N frames; retry immediately when tracking fails")
    max_decode_age: float = Field(0.5, gt=0, le=2, description="Maximum seconds a robot can be tracked without decoding its ID again")
    max_frame_gap: float = Field(0.25, gt=0, le=1, description="Reset optical flow after a longer gap between images (s)")
    fb_error: float = Field(1.0, gt=0, le=5, description="Maximum forward/backward tracking error (pixels)")
    min_points: int = Field(6, ge=4, le=32, description="Minimum consistent feature points needed to accept a track")


class DetectorConfig(_Model):
    family: Literal["tag16h5", "tag25h9", "tag36h10", "tag36h11"] = "tag36h11"
    backend: Literal["auto", "opencv", "pupil"] = "opencv"
    decimate: float = Field(1.0, description="Image downsampling before detection (>1 = faster)")
    corner_refinement: Literal["none", "subpix", "contour", "apriltag"] = "subpix"
    min_marker_perimeter: float = Field(0.02, description="Minimal perimeter relative to the image size")
    mode: Literal["detection", "klt"] = Field("detection", description="Robot positions come from detection every frame, or KLT tracking with periodic decoding")
    compare: bool = Field(False, description="Run both modes on the same frames and compare them; costs extra CPU. Only the selected mode drives robots")
    klt: KLTConfig = KLTConfig()


# --------------------------------------------------------------------------- world
class WorldTag(_Model):
    id: int
    x: float
    y: float


class ParallaxConfig(_Model):
    """Correct for robot tags mounted above the floor (set each robot's calibration.tag_height).

    Seen at an angle, a tag 10 cm above the floor appears several cm away from its robot (much more
    with a camera at head height). The correction needs the camera position, which is estimated
    from the boundary tags by default."""

    enabled: bool = Field(True, description="Correct robot positions for the height of their tag (calibration.tag_height)")
    auto_camera: bool = Field(True, description="Estimate the camera position and height from the boundary tags (otherwise use the values below)")
    fov_deg: float = Field(70.0, gt=10, lt=170, description="Horizontal field of view, used when the camera looks almost straight down (typical phone: 65-78)")
    camera_x: float = Field(0.0, description="Manual: ground point below the camera, x (m)")
    camera_y: float = Field(0.0, description="Manual: ground point below the camera, y (m)")
    camera_height: float = Field(2.0, gt=0, description="Manual: camera height above the floor (m)")


class WorldConfig(_Model):
    tags: List[WorldTag] = Field(
        default_factory=lambda: [
            WorldTag(id=0, x=0.0, y=0.0),
            WorldTag(id=1, x=1.6, y=0.0),
            WorldTag(id=2, x=1.6, y=1.0),
            WorldTag(id=3, x=0.0, y=1.0),
        ],
        description="Tags delimiting the world and their physical coordinates (tag centre, in m)",
    )
    use_tag_corners: bool = Field(
        False,
        description="Also use the 4 corners of the world tags (assumes aligned tags, top towards +y)",
    )
    tag_size: float = Field(0.10, description="Side of the world tags (m), used with use_tag_corners")
    min_tags: int = Field(4, ge=4, description="Minimal number of visible world tags to (re)compute H")
    homography_mode: Literal["continuous", "locked"] = Field(
        "continuous",
        description="continuous: H recomputed on every frame; locked: computed once then frozen (can be re-locked)",
    )
    relock_on_move: bool = Field(
        True, description="locked mode: recompute H when the boundary tags no longer match it (camera bumped)")
    smoothing: float = Field(0.0, ge=0.0, lt=1.0, description="Exponential smoothing of H (0 = none)")
    ransac_threshold: float = Field(0.02, description="RANSAC threshold (world units) when > 4 points")
    max_reprojection_error: float = Field(0.05, description="H rejected when the mean error exceeds this threshold (m)")
    tag_hold: float = Field(1.5, ge=0, description="A boundary tag missed in a frame is kept at its last position this long (s), "
                                                    "as long as the camera does not move: a small or oblique tag is decoded in some frames only")
    pose_smoothing: float = Field(0.3, ge=0.0, lt=1.0, description="Exponential smoothing of robot poses")
    velocity_smoothing: float = Field(0.6, ge=0.0, lt=1.0, description="Exponential smoothing of estimated velocities")
    parallax: ParallaxConfig = ParallaxConfig()


class LogicalFrameConfig(_Model):
    """Mapping between the physical frame (m) and the GAMA (logical) frame."""

    width: float = Field(100.0, description="GAMA world width")
    height: float = Field(62.5, description="GAMA world height")
    origin: Literal["top_left", "bottom_left"] = Field(
        "top_left", description="GAMA: origin at the top left, y pointing down"
    )
    heading_unit: Literal["deg", "rad"] = "deg"
    physical_bounds: Optional[List[float]] = Field(
        None,
        description="Physical [xmin, ymin, xmax, ymax] matching the GAMA world (default: bounding box of the tags)",
    )
    requests_in_logical: bool = Field(True, description="GAMA requests (speed/heading) are in logical units")


# --------------------------------------------------------------------------- robots
class CalibrationData(_Model):
    """Per-robot model turning physical body commands into raw actuator commands."""

    heading_offset: float = Field(0.0, description="Angle (rad) added to the tag heading to get the robot heading")
    tag_offset_x: float = Field(0.0, description="Robot centre position in the tag frame (m, forward)")
    tag_offset_y: float = Field(0.0, description="Robot centre position in the tag frame (m, to the left)")
    tag_height: float = Field(0.0, description="Tag height above the floor (m), for parallax correction")
    # twist output
    linear_gain: float = Field(1.0, description="Raw command per m/s")
    linear_deadband: float = Field(0.0, description="Minimal raw command to move")
    angular_gain: float = Field(1.0, description="Raw command per rad/s")
    angular_deadband: float = 0.0
    # wheels output
    wheel_gain: float = Field(1.0, description="Raw wheel command per m/s")
    wheel_deadband: float = 0.0
    wheel_base: float = Field(0.1, description="Effective wheel base (m)")
    right_wheel_scale: float = Field(1.0, description="Factor applied to the right wheel (imbalance)")
    wheel_turn_deadband: Optional[float] = Field(
        None, description="Minimal raw wheel command to turn in place (empty = wheel_deadband)")
    invert_left: bool = Field(False, description="Left wheel turns backwards for a positive raw command")
    invert_right: bool = Field(False, description="Right wheel turns backwards for a positive raw command")
    # common
    drift_per_meter: float = Field(0.0, description="Angular drift (rad/m) in a straight line, compensated")
    max_linear: float = Field(0.5, description="Max physical linear speed (m/s)")
    max_angular: float = Field(3.0, description="Max physical angular speed (rad/s)")
    max_raw: float = Field(1.0, description="Saturation of raw commands")
    invert_linear: bool = False
    invert_angular: bool = False
    calibrated_at: Optional[str] = None


class OutputConfig(_Model):
    type: Literal["auto", "twist", "wheels", "json"] = Field(
        "auto",
        description="auto: whatever the robot's driver listens to on ROS (wheels first, then cmd_vel); "
        "twist: geometry_msgs/Twist; wheels: Float64MultiArray [left, right]; json: std_msgs/String",
    )
    topic: str = Field("/{name}/cmd_vel", description="Output topic ({name} = robot name); with auto, used until a driver is found")


class HomePose(_Model):
    """Where the robot starts a GAMA run, in GAMA (logical) coordinates."""

    x: float
    y: float
    heading: Optional[float] = Field(None, description="Final heading in GAMA units (empty = any)")


class RobotConfig(_Model):
    name: str
    tag_id: int = Field(..., description="Id of the tag carried by the robot (negative = not assigned yet)")
    enabled: bool = True
    controller: str = "heading_pid"
    controller_params: Dict[str, Any] = Field(default_factory=dict)
    output: OutputConfig = OutputConfig()
    calibration: CalibrationData = CalibrationData()
    home: Optional[HomePose] = Field(None, description="Start position (GAMA coordinates) used by 'Place robots' / {\"place\": \"home\"}")

    @field_validator("name")
    @classmethod
    def _valid_name(cls, v: str) -> str:
        import re

        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", v):
            raise ValueError("the name must be a valid ROS identifier (letters, digits, _)")
        return v


# --------------------------------------------------------------------------- infra
class RosConfig(_Model):
    bus: Literal["auto", "ros2", "loopback"] = Field(
        "auto", description="auto: ROS 2 when rclpy is available, otherwise loopback (no ROS)"
    )
    domain_id: Optional[int] = Field(None, description="ROS_DOMAIN_ID (empty = environment variable)")
    node_name: str = "tango_middleware"
    namespace: str = "/tango"
    frame_id: str = "tango_world"
    publish_rate: float = Field(10.0, gt=0, description="World state publication rate (Hz)")
    control_rate: float = Field(20.0, gt=0, description="Control loop rate (Hz)")
    qos_depth: int = 10
    publish_per_robot_topics: bool = True
    discovery: bool = Field(True, description="Watch the ROS network for robot drivers (nodes subscribed to a command topic)")
    discovery_topics: List[str] = Field(
        default_factory=lambda: ["cmd_vel", "wheels"],
        description="Last part of the command topics a robot driver listens to, e.g. /robot1/cmd_vel",
    )
    discovery_ignore: List[str] = Field(default_factory=list, description="Namespaces found on ROS that are not robots of this field")


class GotoConfig(_Model):
    """Built-in 'go to position' used to place the robots (GAMA {"goto": ...} / {"place": ...})."""

    speed_fraction: float = Field(0.5, gt=0, le=1, description="Travel speed as a fraction of each robot's max_linear")
    position_tolerance: float = Field(0.02, gt=0, description="Arrived when closer than this (m)")
    heading_tolerance: float = Field(5.0, gt=0, description="Final heading tolerance (degrees)")
    k_distance: float = Field(1.5, gt=0, description="Speed gain on the remaining distance (1/s)")
    k_heading: float = Field(2.5, gt=0, description="Turn gain on the heading error (1/s)")
    max_turn_rate: float = Field(1.5, gt=0, description="Max turn rate while placing (rad/s)")
    clearance: float = Field(0.18, ge=0, description="Wait when another robot is closer than this, in front (m)")
    timeout: float = Field(60.0, gt=0, description="Give up after (s)")


class SafetyConfig(_Model):
    request_timeout: float = Field(1.0, description="Stop when no GAMA request for (s), 0 = never")
    tag_lost_timeout: float = Field(0.5, description="Stop when the robot tag has been lost for (s)")
    min_distance: float = Field(
        0.15, ge=0, description="A robot driven by GAMA never moves towards another robot closer than this (m, centre to centre); "
                                "it may still turn or move away. 0 = off")
    stop_out_of_bounds: bool = True
    bounds_margin: float = Field(0.0, description="Margin (m) around the area (negative = inside)")


class WebConfig(_Model):
    enabled: bool = True
    host: str = Field("127.0.0.1", description="0.0.0.0 for access from the network")
    port: int = 8080
    preview_fps: float = 10.0
    jpeg_quality: int = 75
    allow_code_edit: bool = Field(True, description="Allow editing controllers from the interface")


class PluginsConfig(_Model):
    dirs: List[str] = Field(default_factory=lambda: ["controllers"], description="User controller directories")
    auto_reload: bool = Field(True, description="Reload modified files automatically")


class AppConfig(_Model):
    camera: CameraConfig = CameraConfig()
    cameras: List[CameraConfig] = Field(
        default_factory=list,
        description="Additional cameras. All of them see the same boundary tags (at least 4 floor tags known in each view); "
                    "robots seen by several cameras are fused. Phone settings (port, pairing code) are those of the main camera.")
    detector: DetectorConfig = DetectorConfig()
    world: WorldConfig = WorldConfig()
    logical: LogicalFrameConfig = LogicalFrameConfig()
    robots: List[RobotConfig] = Field(
        default_factory=lambda: [
            RobotConfig(name="robot1", tag_id=10),
            RobotConfig(name="robot2", tag_id=11),
        ]
    )
    ros: RosConfig = RosConfig()
    safety: SafetyConfig = SafetyConfig()
    web: WebConfig = WebConfig()
    plugins: PluginsConfig = PluginsConfig()
    goto: GotoConfig = GotoConfig()

    @field_validator("robots")
    @classmethod
    def _unique(cls, robots: List[RobotConfig]) -> List[RobotConfig]:
        names = [r.name for r in robots]
        tags = [r.tag_id for r in robots]
        if len(set(names)) != len(names):
            raise ValueError("duplicate robot names")
        if len(set(tags)) != len(tags):
            raise ValueError("duplicate robot tag_id")
        return robots

    @field_validator("cameras")
    @classmethod
    def _unique_cameras(cls, cams: List[CameraConfig], info) -> List[CameraConfig]:
        main = info.data.get("camera")
        names = [c.name for c in cams] + ([main.name] if main is not None else [])
        if len(set(names)) != len(names):
            raise ValueError("camera names must be unique")
        return cams

    def robot(self, name: str) -> Optional[RobotConfig]:
        return next((r for r in self.robots if r.name == name), None)

    def all_cameras(self) -> List[CameraConfig]:
        """The main camera first, then the enabled additional ones."""
        return [self.camera] + [c for c in self.cameras if c.enabled]

    def camera_named(self, name: Optional[str]) -> Optional[CameraConfig]:
        if not name:
            return self.camera
        return next((c for c in [self.camera, *self.cameras] if c.name == name), None)


# --------------------------------------------------------------------------- IO
def load_config(path: Optional[Path]) -> AppConfig:
    if path is None or not Path(path).exists():
        return AppConfig()
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return AppConfig.model_validate(_migrate(data))


def _migrate(data: Dict[str, Any]) -> Dict[str, Any]:
    """Bring configurations written by older versions up to date."""
    px = (data.get("world") or {}).get("parallax")
    if isinstance(px, dict) and "auto_camera" not in px:
        # Before the camera position was estimated automatically, the parallax correction was off by
        # default because it needed a hand-measured camera position: switch to the new default (on,
        # automatic) unless a camera position had actually been entered.
        manual = px.get("enabled") and (px.get("camera_x") or px.get("camera_y") or px.get("camera_height", 2.0) != 2.0)
        px["auto_camera"] = not manual
        px["enabled"] = True
    return data


def save_config(cfg: AppConfig, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg.model_dump(mode="json"), f, sort_keys=False, allow_unicode=True)
    tmp.replace(path)
