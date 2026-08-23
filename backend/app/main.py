"""
GeoLayout backend — Starlette app (ASGI, no FastAPI dependency).

Built on Starlette + Pydantic directly rather than FastAPI: it's the same
ASGI foundation FastAPI sits on, with one fewer dependency to install for a
local first-cut tool, and request/response validation is handled explicitly
below via the Pydantic models in `models.py`.

Run locally with:  uvicorn app.main:app --reload --port 8420
(see ../README.md for the full local setup)
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, ValidationError
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import actions as actions_mod
from .constraints import coverage_summary, evaluate
from .knowledge_base import STRUCTURE_TEMPLATES, ZONE_TYPE_LIBRARY
from .llm import Action, interpret_chat
from .models import ChatMessage, Constraint, ConstraintRule, Project
from .store import store


# ---------------------------------------------------------------------------
# Small helpers: body parsing/validation, project lookup, and the standard
# "evaluate constraints, persist, serialize" response shape every mutating
# endpoint returns.
# ---------------------------------------------------------------------------

async def parse_body(request: Request, model_cls):
    try:
        raw = await request.json()
    except Exception:
        raw = {}
    try:
        return model_cls.model_validate(raw)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=e.errors())


def get_or_404(project_id: str) -> Project:
    project = store.get(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="project not found")
    return project


def evaluated_response(project: Project, extra: Optional[dict] = None) -> JSONResponse:
    project, violations = evaluate(project)
    store.save(project)
    payload = {
        "project": project.model_dump(mode="json"),
        "violations": [v.model_dump(mode="json") for v in violations],
        "summary": coverage_summary(project),
    }
    if extra:
        payload.update(extra)
    return JSONResponse(payload)


async def http_exception(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)


# ---------------------------------------------------------------------------
# Health & reference data
# ---------------------------------------------------------------------------

async def health(request: Request):
    return JSONResponse({"status": "ok", "llm_configured": bool(os.environ.get("ANTHROPIC_API_KEY"))})


async def knowledge_base(request: Request):
    return JSONResponse({
        "zone_types": ZONE_TYPE_LIBRARY,
        "structure_templates": STRUCTURE_TEMPLATES,
        "constraint_rules": [r.value for r in ConstraintRule],
    })


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------

class CreateProjectBody(BaseModel):
    name: Optional[str] = "Untitled Project"
    site_width: Optional[float] = 30.0
    site_height: Optional[float] = 20.0


async def create_project(request: Request):
    body = await parse_body(request, CreateProjectBody)
    project = Project(name=body.name or "Untitled Project")
    project.site.width = body.site_width or 30.0
    project.site.height = body.site_height or 20.0
    store.create(project)
    return evaluated_response(project)


async def list_projects(request: Request):
    return JSONResponse([
        {"id": p.id, "name": p.name, "structure_type": p.structure_type,
         "zone_count": len(p.zones), "site": p.site.model_dump(mode="json")}
        for p in store.list()
    ])


async def get_project(request: Request):
    project = get_or_404(request.path_params["project_id"])
    return evaluated_response(project)


class ProjectMetaBody(BaseModel):
    name: Optional[str] = None


async def update_project_meta(request: Request):
    project = get_or_404(request.path_params["project_id"])
    body = await parse_body(request, ProjectMetaBody)
    if body.name:
        project.name = body.name
    return evaluated_response(project)


async def delete_project(request: Request):
    project_id = request.path_params["project_id"]
    get_or_404(project_id)
    store.delete(project_id)
    return JSONResponse({"status": "deleted"})


class SiteUpdateBody(BaseModel):
    width: Optional[float] = None
    height: Optional[float] = None


async def update_site(request: Request):
    project = get_or_404(request.path_params["project_id"])
    body = await parse_body(request, SiteUpdateBody)
    if body.width is not None:
        project.site.width = body.width
    if body.height is not None:
        project.site.height = body.height
    return evaluated_response(project)


# ---------------------------------------------------------------------------
# Zones (direct control-panel edits — no LLM round-trip needed for these)
# ---------------------------------------------------------------------------

class ZoneCreateBody(BaseModel):
    zone_type: str
    name: Optional[str] = None
    width: Optional[float] = None
    height: Optional[float] = None
    x: Optional[float] = None
    y: Optional[float] = None


async def add_zone(request: Request):
    project = get_or_404(request.path_params["project_id"])
    body = await parse_body(request, ZoneCreateBody)
    act = Action(action="add_zone", zone_type=body.zone_type, zone_name=body.name,
                 width=body.width, height=body.height, x=body.x, y=body.y)
    actions_mod.apply_actions(project, [act])
    return evaluated_response(project)


class ZoneUpdateBody(BaseModel):
    name: Optional[str] = None
    x: Optional[float] = None
    y: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    locked: Optional[bool] = None


async def update_zone(request: Request):
    project = get_or_404(request.path_params["project_id"])
    zone = project.zone_by_id(request.path_params["zone_id"])
    if not zone:
        raise HTTPException(status_code=404, detail="zone not found")
    body = await parse_body(request, ZoneUpdateBody)
    if body.name is not None:
        zone.name = body.name
    if body.x is not None:
        zone.shape.x = body.x
    if body.y is not None:
        zone.shape.y = body.y
    if body.width is not None:
        zone.shape.width = body.width
    if body.height is not None:
        zone.shape.height = body.height
    if body.locked is not None:
        zone.locked = body.locked
    return evaluated_response(project)


async def delete_zone(request: Request):
    project = get_or_404(request.path_params["project_id"])
    zone_id = request.path_params["zone_id"]
    project.zones = [z for z in project.zones if z.id != zone_id]
    return evaluated_response(project)


# ---------------------------------------------------------------------------
# Constraints (control-panel direct edits)
# ---------------------------------------------------------------------------

class ConstraintBody(BaseModel):
    rule: ConstraintRule
    value: float | List[float]
    unit: Optional[str] = None
    note: Optional[str] = None


async def upsert_global_constraint(request: Request):
    project = get_or_404(request.path_params["project_id"])
    body = await parse_body(request, ConstraintBody)
    existing = next((c for c in project.constraints_global if c.rule == body.rule), None)
    if existing:
        existing.value, existing.unit, existing.note, existing.source = body.value, body.unit, body.note, "user"
    else:
        project.constraints_global.append(Constraint(rule=body.rule, value=body.value, unit=body.unit, note=body.note))
    return evaluated_response(project)


async def delete_global_constraint(request: Request):
    project = get_or_404(request.path_params["project_id"])
    cid = request.path_params["constraint_id"]
    project.constraints_global = [c for c in project.constraints_global if c.id != cid]
    return evaluated_response(project)


async def upsert_zone_constraint(request: Request):
    project = get_or_404(request.path_params["project_id"])
    zone = project.zone_by_id(request.path_params["zone_id"])
    if not zone:
        raise HTTPException(status_code=404, detail="zone not found")
    body = await parse_body(request, ConstraintBody)
    existing = next((c for c in zone.constraints if c.rule == body.rule), None)
    if existing:
        existing.value, existing.unit, existing.note, existing.source = body.value, body.unit, body.note, "user"
    else:
        zone.constraints.append(Constraint(rule=body.rule, value=body.value, unit=body.unit, note=body.note))
    return evaluated_response(project)


async def delete_zone_constraint(request: Request):
    project = get_or_404(request.path_params["project_id"])
    zone = project.zone_by_id(request.path_params["zone_id"])
    if not zone:
        raise HTTPException(status_code=404, detail="zone not found")
    cid = request.path_params["constraint_id"]
    zone.constraints = [c for c in zone.constraints if c.id != cid]
    return evaluated_response(project)


# ---------------------------------------------------------------------------
# Chat — the natural-language entry point
# ---------------------------------------------------------------------------

class ChatBody(BaseModel):
    message: str


async def chat(request: Request):
    project = get_or_404(request.path_params["project_id"])
    body = await parse_body(request, ChatBody)
    project.chat_history.append(ChatMessage(role="user", content=body.message))

    parsed_actions, reply_text, used_llm = interpret_chat(project, body.message)
    apply_notes = actions_mod.apply_actions(project, parsed_actions)

    project.chat_history.append(ChatMessage(role="assistant", content=reply_text))
    return evaluated_response(project, extra={
        "reply": reply_text, "used_llm": used_llm, "actions_applied": apply_notes,
    })


# ---------------------------------------------------------------------------
# App assembly
# ---------------------------------------------------------------------------

_origins = os.environ.get("GEOLAYOUT_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")

routes = [
    Route("/api/health", health, methods=["GET"]),
    Route("/api/knowledge-base", knowledge_base, methods=["GET"]),

    Route("/api/projects", create_project, methods=["POST"]),
    Route("/api/projects", list_projects, methods=["GET"]),
    Route("/api/projects/{project_id}", get_project, methods=["GET"]),
    Route("/api/projects/{project_id}", update_project_meta, methods=["PATCH"]),
    Route("/api/projects/{project_id}", delete_project, methods=["DELETE"]),
    Route("/api/projects/{project_id}/site", update_site, methods=["PATCH"]),

    Route("/api/projects/{project_id}/zones", add_zone, methods=["POST"]),
    Route("/api/projects/{project_id}/zones/{zone_id}", update_zone, methods=["PATCH"]),
    Route("/api/projects/{project_id}/zones/{zone_id}", delete_zone, methods=["DELETE"]),

    Route("/api/projects/{project_id}/constraints/global", upsert_global_constraint, methods=["POST"]),
    Route("/api/projects/{project_id}/constraints/global/{constraint_id}", delete_global_constraint, methods=["DELETE"]),
    Route("/api/projects/{project_id}/constraints/zone/{zone_id}", upsert_zone_constraint, methods=["POST"]),
    Route("/api/projects/{project_id}/constraints/zone/{zone_id}/{constraint_id}", delete_zone_constraint, methods=["DELETE"]),

    Route("/api/projects/{project_id}/chat", chat, methods=["POST"]),
]

# Serve the frontend (a build-free, static ES-module app) from the same
# origin/port as the API, so `uvicorn app.main:app` is the *only* command
# needed to run the whole tool locally. Mounted last so it never shadows
# the /api/* routes above.
_frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"
if _frontend_dir.is_dir():
    routes.append(Mount("/", app=StaticFiles(directory=str(_frontend_dir), html=True), name="frontend"))

middleware = [
    Middleware(CORSMiddleware, allow_origins=_origins, allow_credentials=True, allow_methods=["*"], allow_headers=["*"]),
]

app = Starlette(routes=routes, middleware=middleware, exception_handlers={HTTPException: http_exception})
