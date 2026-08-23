"""Tiny file-persisted project store — no database for a local first-cut tool.

Projects are kept in memory and flushed to a JSON file on every mutation, so
a restart doesn't lose work. This is intentionally simple; swapping in a real
DB later only touches this file.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Dict, Optional

from .models import Project

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_FILE = DATA_DIR / "projects.json"


class ProjectStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._projects: Dict[str, Project] = {}
        self._load()

    def _load(self):
        if DATA_FILE.exists():
            try:
                raw = json.loads(DATA_FILE.read_text())
                for pid, pdata in raw.items():
                    self._projects[pid] = Project.model_validate(pdata)
            except Exception:
                # Corrupt/old-format file — start fresh rather than crash the app.
                self._projects = {}

    def _flush(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = {pid: p.model_dump(mode="json") for pid, p in self._projects.items()}
        DATA_FILE.write_text(json.dumps(payload, indent=2))

    def create(self, project: Project) -> Project:
        with self._lock:
            self._projects[project.id] = project
            self._flush()
        return project

    def get(self, project_id: str) -> Optional[Project]:
        return self._projects.get(project_id)

    def list(self) -> list[Project]:
        return list(self._projects.values())

    def save(self, project: Project) -> Project:
        with self._lock:
            self._projects[project.id] = project
            self._flush()
        return project

    def delete(self, project_id: str) -> None:
        with self._lock:
            self._projects.pop(project_id, None)
            self._flush()


store = ProjectStore()
