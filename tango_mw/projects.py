"""Reusable installation snapshots and resumable setup progress, stored locally."""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

from .config import AppConfig

STEPS = ("project", "sources", "tags", "field", "camera", "robots", "gama", "recognition", "run")


class ProjectStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.lock = threading.RLock()
        self.active_id = None
        try:
            project_id = json.loads((self.root / "active.json").read_text(encoding="utf-8"))["id"]
            self.get(project_id)
            self.active_id = project_id
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _path(self, project_id):
        if not isinstance(project_id, str) or not re.fullmatch(r"[a-f0-9]{32}", project_id):
            raise ValueError("invalid project identifier")
        return self.root / f"{project_id}.json"

    @staticmethod
    def _write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def get(self, project_id):
        with self.lock:
            data = json.loads(self._path(project_id).read_text(encoding="utf-8"))
            AppConfig.model_validate(data["config"])
            return data

    def list(self):
        out = []
        with self.lock:
            for path in self.root.glob("*.json"):
                if path.name == "active.json":
                    continue
                try:
                    data = self.get(path.stem)
                    cfg = data.pop("config")
                    out.append({**data, "cameras": 1 + len(cfg["cameras"]), "robots": len(cfg["robots"]),
                                "active": path.stem == self.active_id})
                except (OSError, ValueError, KeyError, TypeError):
                    continue
        return sorted(out, key=lambda p: p["updated_at"], reverse=True)

    def select(self, project_id):
        with self.lock:
            self.get(project_id)
            self._write(self.root / "active.json", {"id": project_id})
            self.active_id = project_id

    def create(self, name, cfg):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise ValueError("give the project a name (1–120 characters)")
        with self.lock:
            now = time.time()
            data = {"version": 1, "id": uuid.uuid4().hex, "name": name.strip(), "created_at": now,
                    "updated_at": now, "step": "sources", "preparation": {}, "notes": "",
                    "config": cfg.model_dump(mode="json")}
            self._write(self._path(data["id"]), data)
            self.select(data["id"])
            return data

    def save_active(self, cfg):
        with self.lock:
            if not self.active_id:
                return None
            data = self.get(self.active_id)
            data.update(config=cfg.model_dump(mode="json"), updated_at=time.time())
            self._write(self._path(self.active_id), data)
            return data

    def update(self, project_id, patch):
        allowed = {"name", "step", "preparation", "notes"}
        if set(patch) - allowed:
            raise ValueError("only name, step, preparation and notes may be changed here")
        if "step" in patch and patch["step"] not in STEPS:
            raise ValueError("unknown setup step")
        if "name" in patch and (not isinstance(patch["name"], str) or not 1 <= len(patch["name"].strip()) <= 120):
            raise ValueError("give the project a name (1–120 characters)")
        if "preparation" in patch and not isinstance(patch["preparation"], dict):
            raise ValueError("preparation must be an object")
        if "notes" in patch and (not isinstance(patch["notes"], str) or len(patch["notes"]) > 10000):
            raise ValueError("notes must contain at most 10000 characters")
        with self.lock:
            data = self.get(project_id)
            data.update(patch, updated_at=time.time())
            self._write(self._path(project_id), data)
            return data

