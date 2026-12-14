"""Web configuration / administration interface (FastAPI)."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from pydantic import ValidationError

from .. import deploy, tagsheet
from ..app import App
from ..bus.base import topic_map
from ..config import AppConfig, RobotConfig
from ..control.calibration import DEFAULT_OPTIONS, PROCEDURES
from ..vision.camera import probe_cameras
from ..vision.detector import render_tag
from ..vision.mobile import qr_png
from ..vision.trials import TrialOptions

STATIC = Path(__file__).parent / "static"


def _bad(exc: Exception, code: int = 400):
    if isinstance(exc, ValidationError):
        detail = [{"loc": ".".join(str(x) for x in e["loc"]), "msg": e["msg"]} for e in exc.errors()]
        raise HTTPException(code, detail=detail)
    raise HTTPException(code, detail=str(exc))


def create_web_app(app: App) -> FastAPI:
    api = FastAPI(title="Tango middleware", docs_url="/api/docs")
    api.mount("/static", StaticFiles(directory=STATIC), name="static")

    def render_ui(filename):
        # each script and style sheet carries its modification time, so a browser never runs an old one
        # next to a newer middleware
        import re as _re

        html = (STATIC / filename).read_text(encoding="utf-8")
        stamp = lambda m: f'{m.group(1)}/static/{m.group(2)}?v={int((STATIC / m.group(2)).stat().st_mtime)}"'
        html = _re.sub(r'((?:src|href)=")/static/([\w.-]+\.(?:js|css))"', stamp, html)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    @api.get("/")
    def index():
        return render_ui("workspace.html")

    @api.get("/tools")
    def full_controls():
        return render_ui("tools.html")

    # ------------------------------------------------------------------ status
    @api.get("/api/status")
    def status():
        return JSONResponse(json.loads(json.dumps(app.status(), default=float)))

    @api.get("/api/checks")
    def setup_checks():
        """Lighting / image quality checks (ok, warn, bad, unknown) with advice."""
        return app.checks.result

    @api.get("/api/vision/measurements")
    def vision_measurements():
        """Download the current per-camera comparison windows and the settings used to produce them."""
        cameras = [{k: c[k] for k in ("name", "source", "image_size", "fps", "vision")}
                   for c in app.cameras_status()]
        return JSONResponse({"stamp": time.time(), "cameras": cameras,
                             "robots": {str(r.tag_id): r.name for r in app.cfg.robots if r.tag_id >= 0}},
                            headers={"Content-Disposition": 'attachment; filename="tango-vision-comparison.json"',
                                     "Cache-Control": "no-store"})

    @api.get("/api/vision/trials")
    def trials_list():
        return {"current": app.trials.status(), "trials": app.trials.list()}

    @api.post("/api/vision/trials")
    def trials_start(data: Dict[str, Any] = Body(...)):
        try:
            return app.trials.start(TrialOptions.model_validate(data))
        except ValueError as exc:
            _bad(exc, 409)

    @api.delete("/api/vision/trials/current")
    def trials_cancel():
        app.trials.cancel()
        return {"ok": True}

    @api.get("/api/vision/trials/{trial_id}")
    def trials_export(trial_id: str):
        try:
            return JSONResponse(app.trials.get(trial_id), headers={
                "Content-Disposition": 'attachment; filename="tango-vision-trial.json"'})
        except FileNotFoundError:
            raise HTTPException(404, "trial not found")
        except ValueError as exc:
            _bad(exc)

    @api.get("/api/logs")
    def logs(after: int = 0):
        return [r for r in list(app.logs.records) if r["id"] > after]

    @api.get("/api/network")
    def network():
        info = app.bus.network_info()
        return {"info": info, "topic_map": topic_map(app.eff), "bus": app.bus.kind, "bus_error": app.bus_error}

    # ------------------------------------------------------------------ config
    @api.get("/api/config")
    def get_config():
        return app.cfg.model_dump(mode="json")

    @api.get("/api/config/schema")
    def get_schema():
        return AppConfig.model_json_schema()

    @api.get("/api/projects")
    def projects_list():
        return {"active_id": app.projects.active_id, "projects": app.projects.list()}

    @api.post("/api/projects")
    def projects_create(data: Dict[str, Any] = Body(...)):
        try:
            cfg = app.cfg.model_copy(deep=True)
            if data.get("empty"):
                cfg.robots = []
            if "config" in data:
                cfg = AppConfig.model_validate(data["config"])
            project = app.projects.create(data.get("name", ""), cfg)
            if cfg != app.cfg:
                app.manager.set_estop(True)
                app.cancel_sequence()
                for name in list(app.manager.robots):
                    app.handle_request(name, {"stop": True}, "project")
                app.manager.step(time.time(), app.snapshot)
                app.apply_config(cfg)
            app.save()
            return project
        except (ValueError, OSError) as exc:
            _bad(exc)

    @api.get("/api/projects/{project_id}")
    def projects_get(project_id: str):
        try:
            return app.projects.get(project_id)
        except FileNotFoundError:
            raise HTTPException(404, "project not found")
        except (ValueError, KeyError) as exc:
            _bad(exc)

    @api.patch("/api/projects/{project_id}")
    def projects_update(project_id: str, data: Dict[str, Any] = Body(...)):
        try:
            return app.projects.update(project_id, data)
        except FileNotFoundError:
            raise HTTPException(404, "project not found")
        except (ValueError, KeyError) as exc:
            _bad(exc)

    @api.post("/api/projects/{project_id}/load")
    def projects_load(project_id: str):
        try:
            project = app.projects.get(project_id)
            cfg = AppConfig.model_validate(project["config"])
            app.trials.cancel("another project loaded")
            app.manager.set_estop(True)
            app.cancel_sequence()
            for name in list(app.manager.robots):
                app.handle_request(name, {"stop": True}, "project")
            app.manager.step(time.time(), app.snapshot)
            app.apply_config(cfg)
            app.projects.select(project_id)
            app.save()
            return {"project": project, "stopped": True}
        except FileNotFoundError:
            raise HTTPException(404, "project not found")
        except (ValueError, KeyError, OSError) as exc:
            _bad(exc)

    @api.get("/api/projects/{project_id}/export")
    def projects_export(project_id: str):
        project = projects_get(project_id)
        return JSONResponse(project, headers={"Content-Disposition": 'attachment; filename="tango-project.json"'})

    @api.post("/api/robots")
    def robots_add(data: Dict[str, Any] = Body(...)):
        try:
            cfg = app.cfg.model_dump(mode="json")
            robot = RobotConfig.model_validate(data)
            if robot.tag_id in {t.id for t in app.cfg.world.tags}:
                raise ValueError("this tag ID is already used by the field; choose a separate robot tag")
            cfg["robots"].append(robot.model_dump(mode="json"))
            app.apply_config(AppConfig.model_validate(cfg))
            app.save()
            return robot.model_dump(mode="json")
        except ValueError as exc:
            _bad(exc)

    @api.put("/api/config")
    def put_config(data: Dict[str, Any] = Body(...), save: bool = False):
        try:
            cfg = AppConfig.model_validate(data)
        except ValidationError as exc:
            _bad(exc)
        app.apply_config(cfg)
        if save:
            app.save()
        return {"ok": True, "saved": save}

    @api.patch("/api/config/values")
    def patch_values(data: Dict[str, Any] = Body(...)):
        """Apply just the edited fields, preserving measurements saved by background procedures."""
        cur = app.cfg.model_dump(mode="json")
        try:
            changes = data["changes"]
            if not isinstance(changes, list) or not 1 <= len(changes) <= 300:
                raise ValueError("supply 1–300 field changes")
            for change in changes:
                path = change["path"]
                if not isinstance(path, list) or not path or len(path) > 12:
                    raise ValueError("invalid setting path")
                target = cur
                for key in path[:-1]:
                    target = target[int(key)] if isinstance(target, list) else target[key]
                key = int(path[-1]) if isinstance(target, list) else path[-1]
                if isinstance(target, dict) and key not in target:
                    raise ValueError("unknown setting")
                target[key] = change["value"]
            app.apply_config(AppConfig.model_validate(cur))
            return {"config": app.cfg.model_dump(mode="json")}
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            _bad(exc)

    @api.patch("/api/config/{section}")
    def patch_section(section: str, data: Any = Body(...), save: bool = False):
        cur = app.cfg.model_dump(mode="json")
        if section not in cur:
            raise HTTPException(404, f"unknown section: {section}")
        cur[section] = data
        try:
            cfg = AppConfig.model_validate(cur)
        except ValidationError as exc:
            _bad(exc)
        app.apply_config(cfg)
        if save:
            app.save()
        return {"ok": True}

    @api.post("/api/config/save")
    def save_cfg():
        return {"path": str(app.save())}

    # ------------------------------------------------------------------ video
    def _camera(name: Optional[str]) -> Optional[str]:
        if name and name not in app.units:
            raise HTTPException(404, f"unknown camera: {name}")
        return name

    @api.get("/api/cameras/status")
    def cameras_status():
        """Every camera: state, homography, estimated position, robots it sees."""
        return app.cameras_status()

    @api.get("/api/snapshot.jpg")
    def snapshot(camera: Optional[str] = None):
        jpg = app.annotated_jpeg(camera=_camera(camera))
        if jpg is None:
            raise HTTPException(503, "no image")
        return Response(jpg, media_type="image/jpeg")

    @api.get("/api/stream.mjpg")
    def stream(camera: Optional[str] = None, raw: bool = False):
        cam = _camera(camera)

        def gen():
            period = 1.0 / max(app.cfg.web.preview_fps, 0.5)
            last_seq = -1
            while True:
                t0 = time.time()
                u = app.unit(cam)
                if u is not None and u.frame_seq != last_seq:
                    last_seq = u.frame_seq
                    jpg = app.annotated_jpeg(camera=cam, raw=raw)
                    if jpg:
                        yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n"
                time.sleep(max(0.01, period - (time.time() - t0)))

        return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")

    @api.post("/api/cameras/{name}/crop")
    def set_crop(name: str, data: Dict[str, Any] = Body(...)):
        """{"mode": "field", "margin"?: 0.08} crops to the located field, {"mode": "none"} removes the
        crop, {"crop": [l, t, r, b]} sets it. Applied at once and saved."""
        cur = app.cfg.model_dump(mode="json")
        cams = [cur["camera"], *cur["cameras"]]
        target = next((c for c in cams if c["name"] == name), None)
        if target is None:
            raise HTTPException(404, f"unknown camera: {name}")
        mode = data.get("mode")
        try:
            if mode == "field":
                target["crop"] = app.crop_to_field(name, float(data.get("margin", 0.08)))
            elif mode == "none":
                target["crop"] = None
            else:
                target["crop"] = data.get("crop")
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        try:
            cfg = AppConfig.model_validate(cur)
        except ValidationError as exc:
            _bad(exc)
        app.apply_config(cfg)
        if data.get("save", True):
            app.save()
        return {"ok": True, "crop": target["crop"]}

    @api.get("/api/cameras")
    def cameras():
        return probe_cameras()

    @api.get("/api/tags/{tag_id}.png")
    def tag_png(tag_id: int, family: Optional[str] = None, size: int = Query(600, ge=50, le=4000)):
        fam = family or app.cfg.detector.family
        try:
            img = render_tag(fam, tag_id, size, quiet_zone=0.2)
        except Exception as exc:
            _bad(exc)
        cv2.putText(img, f"{fam} #{tag_id}", (8, img.shape[0] - 8), cv2.FONT_HERSHEY_SIMPLEX, size / 1200, 0, 1, cv2.LINE_AA)
        ok, buf = cv2.imencode(".png", img)
        return Response(buf.tobytes(), media_type="image/png")

    # ------------------------------------------------------------------ phone camera
    @api.get("/api/mobile")
    def mobile_status():
        any_mobile = any(c.is_mobile for c in app.cfg.all_cameras())
        if app.mobile is None:
            return {"running": False, "source_is_mobile": any_mobile, "error": app.camera_error}
        return {**app.mobile.describe(), "source_is_mobile": True}

    @api.post("/api/mobile/new_code")
    def mobile_new_code():
        return {"pairing_code": app.new_pairing_code()}

    @api.post("/api/mobile/disconnect")
    def mobile_disconnect(camera: Optional[str] = None):
        if app.mobile:
            app.mobile.kick(camera)
        return {"ok": True}

    @api.post("/api/mobile/forget")
    def mobile_forget(camera: str):
        """Unbind the phone of a camera: the next phone that connects takes it."""
        if app.mobile:
            app.mobile.forget(camera)
        return {"ok": True}

    @api.get("/api/mobile/qr.png")
    def mobile_qr(data: str = Query(..., max_length=400)):
        try:
            return Response(qr_png(data), media_type="image/png", headers={"Cache-Control": "max-age=3600"})  # content depends only on the URL
        except Exception as exc:
            _bad(exc)

    # ------------------------------------------------------------------ printable tags
    def _tag_items(which: str, ids: Optional[str], size_mm: Optional[float], robot_size_mm: Optional[float]):
        id_list = [int(x) for x in (ids or "").replace(";", ",").split(",") if x.strip().lstrip("-").isdigit()]
        if which not in ("world", "robots", "all", "custom"):
            raise HTTPException(400, "which must be world, robots, all or custom")
        items = tagsheet.items_for(app.cfg, which, id_list, size_mm, robot_size_mm)
        if not items:
            raise HTTPException(404, "no tag to print")
        return items

    @api.get("/api/tags/list")
    def tag_list():
        """Tags of the configuration (boundary + robots) with their default print size."""
        return {"family": app.cfg.detector.family, "items": tagsheet.items_for(app.cfg, "all")}

    @api.get("/api/tags/{tag_id}.svg")
    def tag_svg(tag_id: int, size_mm: float = Query(100, gt=5, le=1000), front: bool = False, caption: Optional[str] = None):
        """Vector tag at real size (black square side in mm)."""
        return Response(tagsheet.tag_svg(app.cfg.detector.family, tag_id, size_mm, caption, front), media_type="image/svg+xml")

    @api.get("/print/tags", response_class=HTMLResponse)
    def print_tags(which: str = "all", ids: Optional[str] = None, size_mm: Optional[float] = Query(None, gt=5, le=1000),
                   robot_size_mm: Optional[float] = Query(None, gt=5, le=1000)):
        """A4 print sheet (print at 100 %), with a 100 mm ruler to check the scale."""
        items = _tag_items(which, ids, size_mm, robot_size_mm)
        return HTMLResponse(tagsheet.print_page(app.cfg.detector.family, items, f"Tango tags ({which})"))

    @api.get("/api/tags/archive.zip")
    def tag_archive(which: str = "all", ids: Optional[str] = None, size_mm: Optional[float] = Query(None, gt=5, le=1000),
                    robot_size_mm: Optional[float] = Query(None, gt=5, le=1000)):
        items = _tag_items(which, ids, size_mm, robot_size_mm)
        return Response(tagsheet.archive(app.cfg.detector.family, items), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="tango-tags-{which}.zip"'})

    # ------------------------------------------------------------------ go to position / placement
    @api.post("/api/robots/{name}/goto")
    def robot_goto(name: str, data: Dict[str, Any] = Body(...)):
        """{"x", "y", "heading"?, "frame": "logical"|"physical"} — logical = GAMA units."""
        if app.cfg.robot(name) is None:
            raise HTTPException(404, f"unknown robot: {name}")
        try:
            goal = app.make_goal(data, data.get("frame", "logical"), "web")
        except ValueError as exc:
            _bad(exc)
        app.manager.set_goal(name, goal)
        return {"ok": True}

    @api.delete("/api/robots/{name}/goto")
    def robot_goto_cancel(name: str):
        app.manager.set_goal(name, None)
        return {"ok": True}

    @api.post("/api/place")
    def place(data: Dict[str, Any] = Body(default={})):
        """Bring robots to their home (default) or to {"robots": {name: pose}}, one after the other."""
        names = app.place(data.get("robots") or "home", data.get("frame", "logical"), "web")
        if not names:
            raise HTTPException(400, "nothing to place: set a home position on the robots (select one on the scene, then Set home here)")
        return {"placing": names}

    @api.post("/api/robots/{name}/home_here")
    def home_here(name: str):
        """Use the robot's current position and heading as its home (GAMA coordinates)."""
        cfg = app.cfg.model_copy(deep=True)
        r = cfg.robot(name)
        o = app.snapshot.robots.get(name)
        if r is None:
            raise HTTPException(404, f"unknown robot: {name}")
        if o is None or not o.visible or app.snapshot.H is None:
            raise HTTPException(409, f"{name} is not visible")
        lg = app.logical.pose_to_logical(o.x, o.y, o.theta)
        from ..config import HomePose

        r.home = HomePose(x=round(lg["x"], 2), y=round(lg["y"], 2), heading=round(lg["heading"], 1))
        app.apply_config(cfg)
        if app.config_path:
            app.save()
        return r.home.model_dump()

    @api.post("/api/world/relock")
    def relock():
        app.relock_homography()
        return {"ok": True}

    # ------------------------------------------------------------------ control
    @api.post("/api/estop")
    def estop(on: bool = Body(..., embed=True)):
        app.manager.set_estop(on)
        return {"estop": on}

    @api.post("/api/robots/{name}/request")
    def manual_request(name: str, data: Dict[str, Any] = Body(...)):
        if not app.handle_request(name, data, "web"):
            raise HTTPException(404, f"unknown robot or invalid request: {name}")
        return {"ok": True}

    @api.get("/api/calibration/procedures")
    def procedures():
        return {"procedures": PROCEDURES, "default_options": DEFAULT_OPTIONS}

    @api.post("/api/robots/{name}/calibrate")
    def calibrate(name: str, data: Dict[str, Any] = Body(...)):
        try:
            job = app.manager.start_calibration(name, data.get("procedure", "full"), data.get("options") or {})
        except KeyError:
            raise HTTPException(404, f"unknown robot: {name}")
        except Exception as exc:
            _bad(exc)
        return job.describe()

    @api.get("/api/robots/{name}/calibration")
    def calibration_details(name: str):
        """Last (or running) calibration of a robot with its measurements: points, fits, residuals, path."""
        try:
            return {"job": app.calibration_details(name)}
        except KeyError:
            raise HTTPException(404, f"unknown robot: {name}")

    @api.get("/api/robots/{name}/history")
    def robot_history(name: str, seconds: float = 60.0):
        try:
            return app.robot_history(name, seconds)
        except KeyError:
            raise HTTPException(404, f"unknown robot: {name}")

    @api.delete("/api/robots/{name}/calibrate")
    def cancel_calibration(name: str):
        app.manager.cancel_calibration(name)
        return {"ok": True}

    # ------------------------------------------------------------------ deployment
    @api.get("/api/setup/scan")
    def setup_scan(duration: float = Query(1.0, ge=0.1, le=10.0), camera: Optional[str] = None):
        return deploy.scan_tags(app, duration, _camera(camera))

    @api.post("/api/setup/propose_world")
    def setup_propose_world(data: Dict[str, Any] = Body(...)):
        """Corner tags -> world corners. Width/height (m, centre to centre) are optional: when left
        out they are estimated from the printed tag size (world.tag_size), no measuring needed."""
        scan = deploy.scan_tags(app, min(10.0, max(0.1, float(data.get("duration", 1.0)))), _camera(data.get("camera")))
        rot, mirror, ids = int(data.get("rotation", 0)), bool(data.get("mirror", False)), data.get("ids")
        ordered = data.get("ordered") is True
        estimated = None
        try:
            width, height = data.get("width"), data.get("height")
            if not width or not height:
                tag_size = float(data.get("tag_size", app.cfg.world.tag_size))
                if not 0 < tag_size < float("inf"):
                    raise ValueError("Enter a positive printed tag size")
                if data.get("shape") == "quadrilateral":
                    tags, estimated = deploy.estimate_quadrilateral(scan, tag_size, ids)
                    return {"tags": tags, "scan": scan, "estimated": estimated}
                estimated = deploy.estimate_field(scan, tag_size, rot, mirror, ids, ordered)
                width, height = width or estimated["width"], height or estimated["height"]
            tags = deploy.propose_world_corners(scan["tags"], float(width), float(height), rot, mirror, ids, ordered)
        except (ValueError, KeyError) as exc:
            _bad(exc)
        return {"tags": tags, "scan": scan, "estimated": estimated}

    @api.post("/api/setup/measure_tags")
    def setup_measure(data: Dict[str, Any] = Body(default={})):
        scan = deploy.scan_tags(app, float(data.get("duration", 1.0)))
        try:
            return {"tags": deploy.measure_tags(scan, data.get("ids")), "scan": scan}
        except ValueError as exc:
            _bad(exc)

    @api.get("/api/setup/discover_robots")
    def setup_discover(template: Optional[str] = None):
        tpl = template or (app.cfg.robots[0].output.topic if app.cfg.robots else "/{name}/cmd_vel")
        try:
            return {**deploy.discover_robots(app.bus.network_info(), tpl, app.cfg), "template": tpl}
        except ValueError as exc:
            _bad(exc)

    @api.get("/api/discovery")
    def discovery_get(refresh: bool = False):
        snap = app.discovery_tick() if refresh else app.discovery.snapshot
        return {**snap, "enabled": app.cfg.ros.discovery, "bus": app.bus.kind, "error": app.discovery.error}

    @api.post("/api/discovery/adopt")
    def discovery_adopt(data: Dict[str, Any] = Body(...)):
        try:
            r = app.adopt_robot(str(data.get("name", "")), data.get("output"))
        except (ValueError, ValidationError) as exc:
            _bad(exc)
        return {"robot": r.model_dump()}

    @api.post("/api/discovery/fix/{name}")
    def discovery_fix(name: str):
        try:
            return {"output": app.fix_robot_output(name)}
        except ValueError as exc:
            _bad(exc)

    @api.post("/api/discovery/ignore")
    def discovery_ignore(data: Dict[str, Any] = Body(...)):
        app.ignore_on_ros(str(data.get("name", "")), bool(data.get("ignore", True)))
        return {"ignored": app.cfg.ros.discovery_ignore}

    @api.post("/api/sequence")
    def sequence_start(data: Dict[str, Any] = Body(...)):
        try:
            return app.start_sequence(str(data.get("kind", "")), data.get("robots"))
        except (ValueError, RuntimeError) as exc:
            _bad(exc)

    @api.delete("/api/sequence")
    def sequence_cancel():
        app.cancel_sequence()
        return app.sequence

    @api.post("/api/robots/{name}/check")
    def robot_check(name: str, data: Dict[str, Any] = Body(default={})):
        try:
            return app.manager.start_check(name, data.get("options") or {}).describe()
        except KeyError:
            _bad(ValueError(f"unknown robot {name}"), 404)
        except RuntimeError as exc:
            _bad(exc, 409)

    @api.post("/api/robots/{name}/identify")
    def identify(name: str, data: Dict[str, Any] = Body(default={})):
        try:
            job = app.manager.start_identify(name, data.get("options") or {})
        except KeyError:
            raise HTTPException(404, f"unknown robot: {name}")
        except Exception as exc:
            _bad(exc)
        return job.describe()

    @api.post("/api/robots/{name}/assign_tag")
    def assign_tag(name: str, tag_id: int = Body(..., embed=True)):
        if app.cfg.robot(name) is None:
            raise HTTPException(404, f"unknown robot: {name}")
        try:
            app.assign_tag(name, tag_id)
        except Exception as exc:
            _bad(exc)
        return {"ok": True}

    # ------------------------------------------------------------------ controllers
    @api.get("/api/controllers")
    def controllers():
        return {**app.registry.describe(), "allow_code_edit": app.cfg.web.allow_code_edit}

    @api.post("/api/controllers/reload")
    def reload_controllers():
        app.registry.reload(force=True)
        return app.registry.describe()

    def _check_edit():
        if not app.cfg.web.allow_code_edit:
            raise HTTPException(403, "code editing disabled (web.allow_code_edit)")

    @api.get("/api/controllers/source/{filename}")
    def get_source(filename: str):
        _check_edit()
        try:
            return {"filename": filename, "code": app.registry.read_source(filename)}
        except FileNotFoundError:
            raise HTTPException(404, filename)
        except Exception as exc:
            _bad(exc)

    @api.put("/api/controllers/source/{filename}")
    def put_source(filename: str, data: Dict[str, str] = Body(...)):
        _check_edit()
        try:
            path = app.registry.write_source(filename, data["code"])
        except SyntaxError as exc:
            raise HTTPException(400, f"Syntax error line {exc.lineno}: {exc.msg}")
        except Exception as exc:
            _bad(exc)
        return {"path": str(path), "errors": app.registry.errors.get(str(path))}

    @api.post("/api/controllers/new")
    def new_controller(data: Dict[str, str] = Body(...)):
        _check_edit()
        try:
            path = app.registry.create(data["name"])
        except FileExistsError as exc:
            raise HTTPException(409, f"already exists: {exc}")
        except Exception as exc:
            _bad(exc)
        return {"path": str(path), "filename": path.name}

    return api
