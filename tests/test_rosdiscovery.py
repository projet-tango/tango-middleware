"""Discovery of robot drivers on the ROS graph (no ROS needed: the graph is faked)."""
from fastapi.testclient import TestClient

from tango_mw.app import App
from tango_mw.config import AppConfig, RobotConfig
from tango_mw.rosdiscovery import RosDiscovery, classify
from tango_mw.web.server import create_web_app

TWIST = "geometry_msgs/msg/Twist"
WHEELS = "std_msgs/msg/Float64MultiArray"


def ep(topic, type_, *nodes):
    return {"topic": topic, "type": type_, "nodes": list(nodes)}


def cfg_with(*robots):
    cfg = AppConfig(camera={"source": "synthetic"})
    cfg.ros.bus = "loopback"
    cfg.robots = [RobotConfig(name=n, tag_id=10 + i, output={"type": t, "topic": tpl}) for i, (n, t, tpl) in enumerate(robots)]
    return cfg


def by_name(snap):
    return {r["name"]: r for r in snap["robots"]}


def test_statuses():
    cfg = cfg_with(("robot1", "wheels", "/{name}/wheels"),
                   ("robot2", "twist", "/{name}/cmd_vel"),
                   ("robot3", "twist", "/{name}/cmd_vel"),
                   ("robot4", "wheels", "/{name}/wheels"))
    graph = [
        ep("/robot1/wheels", WHEELS, "/robot1/alphabot2_wheels"),
        ep("/robot2/wheels", WHEELS, "/robot2/alphabot2_wheels"),     # configured for cmd_vel
        ep("/robot3/cmd_vel", WHEELS, "/robot3/alphabot2_wheels"),    # right topic, wrong type (remapped)
        ep("/robot5/wheels", WHEELS, "/robot5/alphabot2_wheels"),     # not configured
        ep("/robot6/cmd_vel", TWIST),                                 # nobody subscribed: a publisher only
        ep("/cmd_vel", TWIST, "/alphabot_driver"),                    # no namespace
        ep("/tango/robots/robot1/cmd_vel", TWIST, "/gama"),           # the middleware's own interface
    ]
    snap = classify(graph, cfg)
    r = by_name(snap)
    assert r["robot1"]["status"] == "listening" and r["robot1"]["nodes"] == ["/robot1/alphabot2_wheels"]
    assert r["robot2"]["status"] == "mismatch"
    assert r["robot2"]["suggestion"] == {"type": "wheels", "topic": "/{name}/wheels"}
    assert r["robot3"]["status"] == "type_mismatch"
    assert r["robot3"]["suggestion"] == {"type": "wheels", "topic": "/{name}/cmd_vel"}
    assert r["robot4"]["status"] == "offline"
    assert r["robot5"]["status"] == "new" and not r["robot5"]["configured"]
    assert r["robot5"]["suggestion"] == {"type": "wheels", "topic": "/{name}/wheels"}
    assert "robot6" not in r and "tango" not in r and "robots" not in r
    assert [e["topic"] for e in snap["unnamespaced"]] == ["/cmd_vel"]


def test_ignore_and_unavailable():
    cfg = cfg_with()
    cfg.ros.discovery_ignore = ["turtle"]
    snap = classify([ep("/turtle/cmd_vel", TWIST, "/turtle/sim")], cfg)
    assert by_name(snap)["turtle"]["status"] == "ignored"
    assert classify(None, cfg) == {"available": False, "robots": [], "unnamespaced": [], "watch": ["cmd_vel", "wheels"]}


def test_nested_namespace_keeps_prefix_in_template():
    snap = classify([ep("/arena/r1/wheels", WHEELS, "/arena/r1/drv")], cfg_with())
    assert by_name(snap)["r1"]["suggestion"] == {"type": "wheels", "topic": "/arena/{name}/wheels"}


def test_events_on_change():
    cfg = cfg_with(("robot1", "wheels", "/{name}/wheels"))
    d = RosDiscovery()
    assert d.update([], cfg, now=0) == []  # first look: no event, just the state
    ev = d.update([ep("/robot1/wheels", WHEELS, "/robot1/n"), ep("/robot2/wheels", WHEELS, "/robot2/n")], cfg, now=1)
    assert ("info", "robot1: driver listening (/robot1/n)") in ev
    assert any(m.startswith("New robot on ROS: robot2") for _, m in ev)
    assert d.update([ep("/robot1/wheels", WHEELS, "/robot1/n"), ep("/robot2/wheels", WHEELS, "/robot2/n")], cfg, now=2) == []
    ev = d.update([], cfg, now=3)
    assert ("warning", "robot1: driver not on ROS") in ev and ("info", "robot2 left ROS") in ev
    assert by_name(d.snapshot)["robot1"]["since"] == 3


def test_api_adopt_fix_ignore(tmp_path):
    cfg = cfg_with(("robot1", "twist", "/{name}/cmd_vel"))
    cfg.plugins.dirs = [str(tmp_path / "controllers")]
    app = App(cfg, tmp_path / "config.yaml", base_dir=tmp_path)
    app.bus.fake_graph = [ep("/robot1/wheels", WHEELS, "/robot1/w"), ep("/robot2/wheels", WHEELS, "/robot2/w"),
                          ep("/turtle1/cmd_vel", TWIST, "/turtlesim")]
    c = TestClient(create_web_app(app))
    snap = c.get("/api/discovery?refresh=true").json()
    assert by_name(snap)["robot1"]["status"] == "mismatch"

    assert c.post("/api/discovery/fix/robot1").status_code == 200
    assert app.cfg.robot("robot1").output.type == "auto"
    assert app.eff.robot("robot1").output.type == "wheels"
    assert by_name(app.discovery.snapshot)["robot1"]["status"] == "listening"

    r = c.post("/api/discovery/adopt", json={"name": "robot2"}).json()["robot"]
    assert r["output"]["type"] == "auto" and r["tag_id"] < 0
    assert app.eff.robot("robot2").output.model_dump() == {"type": "wheels", "topic": "/{name}/wheels"}
    assert c.post("/api/discovery/adopt", json={"name": "robot2"}).status_code == 400
    assert c.post("/api/discovery/adopt", json={"name": "ghost"}).status_code == 400

    c.post("/api/discovery/ignore", json={"name": "turtle1"})
    assert by_name(app.discovery.snapshot)["turtle1"]["status"] == "ignored"
    assert "turtle1" in AppConfig.model_validate(__import__("yaml").safe_load(open(tmp_path / "config.yaml"))).ros.discovery_ignore
    assert "discovery" in c.get("/api/status").json()


def test_auto_output_follows_the_driver(tmp_path):
    cfg = AppConfig(camera={"source": "synthetic"})  # default robots: output 'auto'
    cfg.ros.bus = "loopback"
    cfg.plugins.dirs = [str(tmp_path / "controllers")]
    assert {r.output.type for r in cfg.robots} == {"auto"}
    app = App(cfg, None, base_dir=tmp_path)
    assert app.eff.robot("robot1").output.type == "twist"  # nothing found yet: Twist on the configured topic
    app.bus.fake_graph = [ep("/robot1/wheels", WHEELS, "/robot1/w"), ep("/robot2/cmd_vel", TWIST, "/robot2/d")]
    app.discovery_tick()
    r = by_name(app.discovery.snapshot)
    assert r["robot1"]["status"] == "listening" and r["robot1"]["output"]["resolved"] == "/robot1/wheels"
    assert app.eff.robot("robot1").output.type == "wheels" and app.eff.robot("robot2").output.type == "twist"
    assert app.manager.robots["robot1"].cfg.output.type == "wheels"
    assert app.cfg.robot("robot1").output.type == "auto"  # the saved configuration does not change
    app.bus.fake_graph = []
    app.discovery_tick()
    assert by_name(app.discovery.snapshot)["robot1"]["status"] == "offline"
    assert app.eff.robot("robot1").output.type == "wheels"  # sticky: a driver restart does not flip the model


def test_graph_type_is_the_subscriber_s_not_the_middleware_s():
    """Before discovery an 'auto' output publishes Twist; the topic then lists Twist AND the driver's
    Float64MultiArray. The driver's own type decides, or 'auto' would lock itself on Twist."""
    from types import SimpleNamespace as NS

    from tango_mw.bus.ros2 import Ros2Bus

    info = lambda ns, node, t: NS(node_namespace=ns, node_name=node, topic_type=t)
    node = NS(
        get_fully_qualified_name=lambda: "/tango/tango_middleware",
        get_topic_names_and_types=lambda: [("/robot1/wheels", ["geometry_msgs/msg/Twist", "std_msgs/msg/Float64MultiArray"])],
        get_subscriptions_info_by_topic=lambda name: [info("/robot1", "alphabot2_wheels", "std_msgs/msg/Float64MultiArray")],
    )
    bus = Ros2Bus.__new__(Ros2Bus)
    bus.node = node
    eps = bus.graph_endpoints(["/robot1/wheels"])
    assert eps == [{"topic": "/robot1/wheels", "type": "std_msgs/msg/Float64MultiArray", "nodes": ["/robot1/alphabot2_wheels"]}]
