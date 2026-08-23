"""
Core data model for a GeoLayout project.

Everything the app knows about a layout lives in a single `Project` document:
a site boundary, a flat list of `Zone`s (rooms / sub-regions / plots — the
model is deliberately generic so it works for a house, an office floor, or a
plotted layout), and constraints at the global and per-zone level.

Units are always meters / square meters internally. The frontend is
responsible for any display-unit conversion.
"""
from __future__ import annotations

import uuid
from enum import Enum
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


def _id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class ConstraintRule(str, Enum):
    MIN_AREA = "min_area"
    MAX_AREA = "max_area"
    MIN_WIDTH = "min_width"
    MIN_HEIGHT = "min_height"
    MAX_WIDTH = "max_width"
    MAX_HEIGHT = "max_height"
    ASPECT_RATIO_RANGE = "aspect_ratio_range"       # value = [min, max]
    MIN_SETBACK = "min_setback"                     # global only, meters from every site edge
    MAX_COVERAGE_RATIO = "max_coverage_ratio"        # global only, 0..1 of site area
    NO_OVERLAP = "no_overlap"                        # global only, always effectively on


class Constraint(BaseModel):
    id: str = Field(default_factory=lambda: _id("c"))
    rule: ConstraintRule
    value: float | List[float]
    unit: Optional[str] = None
    note: Optional[str] = None
    # Where this constraint came from, so the UI/chat can explain itself.
    source: Literal["user", "default"] = "user"


class Shape(BaseModel):
    """Axis-aligned rectangle in site-local coordinates (meters).

    First-cut shape model is rect-only. Polygon support (for GIS-adapted,
    non-rectangular boundaries) is a planned extension — see project notes.
    """
    type: Literal["rect"] = "rect"
    x: float = 0.0
    y: float = 0.0
    width: float = 1.0
    height: float = 1.0

    @property
    def area(self) -> float:
        return round(self.width * self.height, 3)


class Zone(BaseModel):
    id: str = Field(default_factory=lambda: _id("zone"))
    name: str
    type: str  # e.g. "bedroom", "kitchen", "parking", "garden", "plot" — free-form, matched against knowledge base
    shape: Shape
    constraints: List[Constraint] = Field(default_factory=list)
    locked: bool = False  # if true, constraint engine / LLM must not move or resize it
    notes: Optional[str] = None


class Site(BaseModel):
    width: float = 30.0
    height: float = 20.0
    units: Literal["m"] = "m"
    # Future: `boundary_geojson` for real, non-rectangular GIS-sourced parcels.


class ConstraintViolation(BaseModel):
    zone_id: Optional[str] = None  # None => global
    constraint_id: str
    rule: ConstraintRule
    message: str
    severity: Literal["warning", "error"] = "warning"
    auto_fixed: bool = False


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Project(BaseModel):
    id: str = Field(default_factory=lambda: _id("proj"))
    name: str = "Untitled Project"
    structure_type: Optional[str] = None  # e.g. "residential_3bhk", matched against knowledge base
    site: Site = Field(default_factory=Site)
    zones: List[Zone] = Field(default_factory=list)
    constraints_global: List[Constraint] = Field(default_factory=list)
    chat_history: List[ChatMessage] = Field(default_factory=list)

    def zone_by_id(self, zone_id: str) -> Optional[Zone]:
        return next((z for z in self.zones if z.id == zone_id), None)
