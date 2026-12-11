"""ROS 2 bus (rclpy). Uses only standard message packages (std_msgs, geometry_msgs),
so nothing has to be compiled: any ROS 2 distribution (Humble, Jazzy, ...) on
Linux, Windows or macOS works, as does GAMA through rosbridge."""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from typing import Any, Dict, List, Optional

from ..config import AppConfig, RobotConfig
from .base import Bus, env_info, ns_topic, output_topic

log = logging.getLogger(__name__)


def ros_problem() -> Optional[str]:
    """Why ROS 2 cannot be used from this Python, with what to do; None when it can."""
    import os
    import sys
    from pathlib import Path

    prefix = Path(sys.prefix)
    pixi = next((p.parent for p in [prefix, *prefix.parents] if p.name == ".pixi"), None)
    activate = (f"activate the pixi environment first: `cd {pixi}` then `pixi shell` (or `pixi run python -m tango_mw run`)"
                if pixi else "source your ROS 2 installation first (`source /opt/ros/<distro>/setup.bash`, "
                "or `C:\\dev\\ros2_<distro>\\local_setup.ps1` on Windows)")
    try:
        import rclpy  # noqa: F401
        from geometry_msgs.msg import Twist  # noqa: F401
        from std_msgs.msg import String  # noqa: F401
    except ImportError as exc:
        mixed = _mixed_install()
        if mixed:
            return mixed
        return f"ROS 2 is not installed for this Python ({sys.executable}: {exc}). Start the middleware with the Python of your ROS 2 installation, or {activate}"
    except Exception as exc:
        return f"ROS 2 is installed but does not load ({exc}): {activate}"
    if not os.environ.get("AMENT_PREFIX_PATH"):
        return f"ROS 2 is installed for this Python but its environment is not set (AMENT_PREFIX_PATH is empty): {activate}"
    return None


def _mixed_install() -> Optional[str]:
    """rclpy found, but built for another Python: two ROS 2 installations mixed in one environment (say a
    pixi/RoboStack one, plus a binary install whose setup script put its own packages first in PYTHONPATH)."""
    import glob
    import importlib.util
    import os
    import re
    import sys

    try:
        spec = importlib.util.find_spec("rclpy")
    except Exception:
        return None
    if spec is None or not spec.origin:
        return None
    pkg = os.path.dirname(spec.origin)
    tags = sorted({m.group(1) for f in glob.glob(os.path.join(pkg, "_rclpy_pybind11*"))
                   for m in [re.search(r"\.cp(\d+)", os.path.basename(f))] if m})
    mine = f"{sys.version_info[0]}{sys.version_info[1]}"
    if not tags or mine in tags:
        return None
    built = ", ".join(f"{t[0]}.{t[1:]}" for t in tags)
    first = next((p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and os.path.normcase(pkg).startswith(os.path.normcase(os.path.abspath(p)))), None)
    return (f"two ROS 2 installations are mixed: the rclpy found first ({pkg}) is built for Python {built}, "
            f"this is Python {sys.version_info[0]}.{sys.version_info[1]} ({sys.executable})"
            + (f". It comes first because PYTHONPATH starts with {first}, set by the setup script (local_setup) of that "
               f"other installation: open a new terminal and activate only one ROS 2 (with pixi: `pixi shell` alone)" if first else
               ": activate only one ROS 2 installation, in a new terminal"))


def ros_available() -> bool:
    return ros_problem() is None


class Ros2Bus(Bus):
    kind = "ros2"

    def __init__(self, cfg: AppConfig):
        super().__init__(cfg)
        import rclpy
        from geometry_msgs.msg import Point32, PolygonStamped, PoseStamped, Twist
        from std_msgs.msg import Bool, Float64MultiArray, String

        self.rclpy = rclpy
        self.M = dict(Point32=Point32, PolygonStamped=PolygonStamped, PoseStamped=PoseStamped, Twist=Twist,
                      Bool=Bool, Float64MultiArray=Float64MultiArray, String=String)
        self.ctx = None
        self.node = None
        self.executor = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.RLock()
        self._robot_pubs: Dict[str, Dict[str, Any]] = {}
        self._out_pubs: Dict[str, Any] = {}  # name -> (topic, type, publisher)
        self._want_out: Dict[str, Any] = {}  # name -> (topic, type) wanted
        self._out_try: Dict[str, float] = {}  # name -> last creation attempt
        self._graph_cache: Dict[str, Any] = {}
        self._graph_stamp = 0.0

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        rclpy = self.rclpy
        from rclpy.context import Context
        from rclpy.executors import SingleThreadedExecutor

        self.ctx = Context()
        kwargs = {"context": self.ctx}
        if self.cfg.ros.domain_id is not None:
            kwargs["domain_id"] = int(self.cfg.ros.domain_id)
        rclpy.init(**kwargs)
        self.node = rclpy.create_node(self.cfg.ros.node_name, context=self.ctx)
        M, q, ns = self.M, self.cfg.ros.qos_depth, self.cfg.ros.namespace
        n = self.node
        self.pub_world = n.create_publisher(M["String"], ns_topic(ns, "world/state"), q)
        self.pub_h = n.create_publisher(M["Float64MultiArray"], ns_topic(ns, "world/homography"), q)
        self.pub_hl = n.create_publisher(M["Float64MultiArray"], ns_topic(ns, "world/homography_logical"), q)
        self.pub_bounds = n.create_publisher(M["PolygonStamped"], ns_topic(ns, "world/bounds"), q)
        self.pub_robots = n.create_publisher(M["String"], ns_topic(ns, "robots/state"), q)
        self.pub_status = n.create_publisher(M["String"], ns_topic(ns, "status"), q)
        self.requests_topic = ns_topic(ns, "requests")
        n.create_subscription(M["String"], self.requests_topic, lambda m: self._handle_request_text(m.data, "ros"), q)
        n.create_subscription(M["Bool"], ns_topic(ns, "estop"), self._on_estop, q)
        self.executor = SingleThreadedExecutor(context=self.ctx)
        self.executor.add_node(n)
        self._running = True
        self._thread = threading.Thread(target=self._spin, name="ros2-spin", daemon=True)
        self._thread.start()
        self.sync_robots(self.cfg.robots)
        log.info("ROS 2 started: node %s, namespace %s, domain %s", self.cfg.ros.node_name, ns,
                 self.cfg.ros.domain_id if self.cfg.ros.domain_id is not None else env_info().get("ROS_DOMAIN_ID") or 0)

    def _spin(self) -> None:
        while self._running:
            try:
                self.executor.spin_once(timeout_sec=0.1)
            except Exception as exc:  # pragma: no cover
                if self._running:
                    self.errors["spin"] = repr(exc)
                    time.sleep(0.1)

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
        try:
            if self.executor:
                self.executor.shutdown()
            if self.node:
                self.node.destroy_node()
            if self.ctx and self.ctx.ok():
                self.rclpy.shutdown(context=self.ctx)
        except Exception as exc:  # pragma: no cover
            log.warning("ROS 2 shutdown: %s", exc)

    def _on_estop(self, msg) -> None:
        if self.on_estop:
            self.on_estop(bool(msg.data))

    # ------------------------------------------------------------------ robots
    def sync_robots(self, robots: List[RobotConfig]) -> None:
        if self.node is None:
            return
        M, q, ns = self.M, self.cfg.ros.qos_depth, self.cfg.ros.namespace
        with self._lock:
            names = {r.name for r in robots}
            for name in list(self._robot_pubs):
                if name not in names or not self.cfg.ros.publish_per_robot_topics:
                    for ent in self._robot_pubs.pop(name).values():
                        self.node.destroy_publisher(ent) if hasattr(ent, "publish") else self.node.destroy_subscription(ent)
            for name in list(self._out_pubs):
                if name not in names:
                    self.node.destroy_publisher(self._out_pubs.pop(name)[2])
            for name in list(self._want_out):
                if name not in names:
                    del self._want_out[name]
            for r in robots:
                try:
                    if self.cfg.ros.publish_per_robot_topics and r.name not in self._robot_pubs:
                        self._robot_pubs[r.name] = {
                            "pose": self.node.create_publisher(M["PoseStamped"], ns_topic(ns, f"robots/{r.name}/pose"), q),
                            "state": self.node.create_publisher(M["String"], ns_topic(ns, f"robots/{r.name}/state"), q),
                            "req": self.node.create_subscription(
                                M["Float64MultiArray"], ns_topic(ns, f"robots/{r.name}/request"),
                                lambda m, name=r.name: self._on_robot_request(name, m), q),
                            # velocity commands, e.g. from GAMA's ros_moving skill; the middleware does the control
                            "cmd": self.node.create_subscription(
                                M["Twist"], ns_topic(ns, f"robots/{r.name}/cmd_vel"),
                                lambda m, name=r.name: self._on_robot_cmd_vel(name, m), q),
                        }
                    self._want_out[r.name] = (output_topic(r), r.output.type)
                    self._sync_output(r.name)
                except Exception as exc:
                    self.errors[f"robot:{r.name}"] = f"topics invalides: {exc}"
                    log.error("Robot %s: %s", r.name, exc)

    def _on_robot_request(self, name: str, msg) -> None:
        d = list(msg.data)
        if len(d) >= 2 and self.on_request:
            self.on_request(name, {"speed": d[0], "heading": d[1]}, "ros")

    def _on_robot_cmd_vel(self, name: str, msg) -> None:
        if self.on_request:
            self.on_request(name, {"linear": float(msg.linear.x), "angular": float(msg.angular.z)}, "ros")

    # ------------------------------------------------------------------ publish
    def _stamp(self):
        return self.node.get_clock().now().to_msg()

    def _matrix(self, H) -> Any:
        m = self.M["Float64MultiArray"]()
        m.data = [float(v) for v in H.flatten()] if H is not None else []
        return m

    def publish_world(self, state, H, H_logical, bounds) -> None:
        if self.node is None:
            return
        String = self.M["String"]
        self.pub_world.publish(String(data=json.dumps(state)))
        self.pub_robots.publish(String(data=json.dumps({"stamp": state.get("stamp"), "robots": state.get("robots", {})})))
        if H is not None:
            self.pub_h.publish(self._matrix(H))
            self.pub_hl.publish(self._matrix(H_logical))
        poly = self.M["PolygonStamped"]()
        poly.header.stamp = self._stamp()
        poly.header.frame_id = self.cfg.ros.frame_id
        poly.polygon.points = [self.M["Point32"](x=float(x), y=float(y), z=0.0) for x, y in bounds]
        self.pub_bounds.publish(poly)

    def publish_robot(self, name: str, state: Dict[str, Any]) -> None:
        ent = self._robot_pubs.get(name)
        if not ent:
            return
        p = self.M["PoseStamped"]()
        p.header.stamp = self._stamp()
        p.header.frame_id = self.cfg.ros.frame_id
        p.pose.position.x = float(state["x"])
        p.pose.position.y = float(state["y"])
        th = float(state["theta"])
        p.pose.orientation.z = math.sin(th / 2)
        p.pose.orientation.w = math.cos(th / 2)
        ent["pose"].publish(p)
        ent["state"].publish(self.M["String"](data=json.dumps(state)))

    def publish_status(self, status: Dict[str, Any]) -> None:
        if self.node is not None:
            self.pub_status.publish(self.M["String"](data=json.dumps(status)))

    def _sync_output(self, name: str) -> None:
        """The command publisher of a robot, as wanted (topic and type). Called with the lock held. When the type
        changes (an 'auto' output that found its driver), the old publisher must be gone before a publisher of
        another type can exist on the same topic; if that fails, it is tried again with the next command."""
        want = self._want_out.get(name)
        cur = self._out_pubs.get(name)
        if want is None or (cur is not None and (cur[0], cur[1]) == want):
            return
        if cur is not None:
            self.node.destroy_publisher(self._out_pubs.pop(name)[2])
        topic, kind = want
        mtype = {"twist": self.M["Twist"], "wheels": self.M["Float64MultiArray"], "json": self.M["String"]}[kind]
        self._out_try[name] = time.time()
        try:
            self._out_pubs[name] = (topic, kind, self.node.create_publisher(mtype, topic, self.cfg.ros.qos_depth))
            self.errors.pop(f"robot:{name}", None)
            log.info("%s: commands published on %s (%s)", name, topic, kind)
        except Exception as exc:
            self.errors[f"robot:{name}"] = f"cannot publish on {topic} ({kind}) yet: {exc}"
            log.warning("%s: cannot publish on %s (%s) yet, retrying: %s", name, topic, kind, exc)

    def publish_command(self, robot: RobotConfig, raw: Dict[str, Any]) -> None:
        if self.node is None:
            return
        with self._lock:  # never while the publisher is being replaced
            if robot.name in self._want_out and robot.name not in self._out_pubs and time.time() - self._out_try.get(robot.name, 0.0) > 0.5:
                self._sync_output(robot.name)
            cur = self._out_pubs.get(robot.name)
            if cur is None:
                return
            self._publish(cur, raw)

    def _publish(self, cur, raw: Dict[str, Any]) -> None:
        _, kind, pub = cur
        if kind == "twist":
            m = self.M["Twist"]()
            m.linear.x = float(raw.get("linear", 0.0))
            m.linear.y = float(raw.get("lateral", 0.0))
            m.angular.z = float(raw.get("angular", 0.0))
        elif kind == "wheels":
            m = self.M["Float64MultiArray"]()
            m.data = [float(v) for v in raw.get("wheels", [0.0, 0.0])]
        else:
            m = self.M["String"](data=json.dumps(raw))
        pub.publish(m)

    # ------------------------------------------------------------------ discovery
    def network_info(self) -> Dict[str, Any]:
        """Snapshot of the ROS graph (cached 1 s)."""
        now = time.time()
        if now - self._graph_stamp < 1.0 and self._graph_cache:
            return self._graph_cache
        n = self.node
        info: Dict[str, Any] = {"available": True, "env": env_info(), "node": n.get_fully_qualified_name()}
        try:
            from rclpy.utilities import get_rmw_implementation_identifier

            info["rmw"] = get_rmw_implementation_identifier()
        except Exception:
            info["rmw"] = None
        info["domain_id"] = self.ctx.get_domain_id() if hasattr(self.ctx, "get_domain_id") else None
        nodes = []
        for name, ns in n.get_node_names_and_namespaces():
            fq = (ns.rstrip("/") + "/" + name) if ns else "/" + name
            nodes.append(fq)
        info["nodes"] = sorted(set(nodes))
        topics = []
        for name, types in n.get_topic_names_and_types():
            row = {"name": name, "types": types, "publishers": n.count_publishers(name), "subscribers": n.count_subscribers(name)}
            topics.append(row)
        info["topics"] = sorted(topics, key=lambda r: r["name"])
        try:
            info["services"] = sorted(s for s, _ in n.get_service_names_and_types())
        except Exception:
            info["services"] = []
        self._graph_cache, self._graph_stamp = info, now
        return info

    def graph_endpoints(self, extra_topics: List[str]) -> Optional[List[Dict[str, Any]]]:
        if self.node is None:
            return None
        from ..rosdiscovery import WATCH_TYPES

        n = self.node
        me = n.get_fully_qualified_name()
        extra = set(extra_topics)
        out = []
        for name, types in n.get_topic_names_and_types():
            kind = next((t for t in types if t in WATCH_TYPES), None)
            if kind is None and name not in extra:
                continue
            try:
                infos = n.get_subscriptions_info_by_topic(name)
            except Exception:
                continue
            # the type each SUBSCRIBER asks for: the topic's own list of types also holds what the middleware
            # publishes there (Twist while an 'auto' output is unresolved), which would be taken for the driver's
            by_type: Dict[str, set] = {}
            for i in infos:
                node = i.node_namespace.rstrip("/") + "/" + i.node_name
                if node != me:
                    by_type.setdefault(getattr(i, "topic_type", "") or kind or (types[0] if types else ""), set()).add(node)
            if not by_type:
                out.append({"topic": name, "type": kind or (types[0] if types else ""), "nodes": []})
            for t, nodes in sorted(by_type.items()):
                if t in WATCH_TYPES or name in extra:
                    out.append({"topic": name, "type": t, "nodes": sorted(nodes)})
        return out

    def robot_presence(self, robot: RobotConfig) -> Dict[str, Any]:
        """A robot is considered reachable if some node subscribes to its command topic."""
        if self.node is None:
            return {"known": False}
        topic = self.node.resolve_topic_name(output_topic(robot)) if hasattr(self.node, "resolve_topic_name") else output_topic(robot)
        try:
            infos = self.node.get_subscriptions_info_by_topic(topic)
            subs = sorted({(i.node_namespace.rstrip("/") + "/" + i.node_name) for i in infos})
        except Exception:
            subs = []
        return {"known": True, "topic": topic, "subscribers": subs, "online": len(subs) > 0}

    def requests_publishers(self) -> Optional[int]:
        if self.node is None:
            return None
        try:
            infos = self.node.get_publishers_info_by_topic(self.requests_topic)
            return len(infos)
        except Exception:
            return None
