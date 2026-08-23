"""
Market-average sizing/shape knowledge base.

This grounds two things:
  1. The LLM's suggestions (it's given this table as context so it proposes
     realistic sizes rather than hallucinating).
  2. The offline fallback parser, so the tool is still useful with no LLM
     API key configured.

Figures are typical India-context residential/commercial ballparks (sqm,
and a "typical" width:height aspect ratio) — a first-cut default. This is
meant to be edited/extended per-market; nothing about the app hardcodes
these numbers outside this file.
"""
from __future__ import annotations

from typing import TypedDict


class ZoneTypeSpec(TypedDict):
    label: str
    typical_area_sqm: tuple[float, float]  # (low, high) market-average range
    typical_aspect_ratio: tuple[float, float]  # width:height range
    min_dimension_m: float  # a dimension smaller than this is impractical


ZONE_TYPE_LIBRARY: dict[str, ZoneTypeSpec] = {
    "master_bedroom": {"label": "Master Bedroom", "typical_area_sqm": (14, 22), "typical_aspect_ratio": (1.0, 1.3), "min_dimension_m": 3.0},
    "bedroom": {"label": "Bedroom", "typical_area_sqm": (9, 14), "typical_aspect_ratio": (1.0, 1.3), "min_dimension_m": 2.7},
    "living_room": {"label": "Living Room", "typical_area_sqm": (18, 28), "typical_aspect_ratio": (1.1, 1.5), "min_dimension_m": 3.3},
    "kitchen": {"label": "Kitchen", "typical_area_sqm": (7, 12), "typical_aspect_ratio": (1.0, 1.6), "min_dimension_m": 2.1},
    "dining": {"label": "Dining", "typical_area_sqm": (9, 14), "typical_aspect_ratio": (1.0, 1.4), "min_dimension_m": 2.7},
    "bathroom": {"label": "Bathroom", "typical_area_sqm": (3, 5.5), "typical_aspect_ratio": (1.0, 1.6), "min_dimension_m": 1.5},
    "study": {"label": "Study / Home Office", "typical_area_sqm": (7, 11), "typical_aspect_ratio": (1.0, 1.3), "min_dimension_m": 2.4},
    "balcony": {"label": "Balcony", "typical_area_sqm": (4, 9), "typical_aspect_ratio": (1.5, 3.0), "min_dimension_m": 1.2},
    "parking": {"label": "Parking (per car)", "typical_area_sqm": (13, 16), "typical_aspect_ratio": (1.8, 2.4), "min_dimension_m": 2.4},
    "garden": {"label": "Garden / Lawn", "typical_area_sqm": (15, 60), "typical_aspect_ratio": (0.7, 2.0), "min_dimension_m": 2.0},
    "office_cabin": {"label": "Office Cabin", "typical_area_sqm": (9, 16), "typical_aspect_ratio": (1.0, 1.4), "min_dimension_m": 2.7},
    "open_workstation_bay": {"label": "Open Workstation Bay", "typical_area_sqm": (30, 80), "typical_aspect_ratio": (1.2, 2.2), "min_dimension_m": 4.0},
    "conference_room": {"label": "Conference Room", "typical_area_sqm": (16, 32), "typical_aspect_ratio": (1.2, 1.8), "min_dimension_m": 3.6},
    "reception": {"label": "Reception / Lobby", "typical_area_sqm": (12, 25), "typical_aspect_ratio": (1.0, 1.8), "min_dimension_m": 3.0},
    "warehouse_bay": {"label": "Warehouse Storage Bay", "typical_area_sqm": (100, 500), "typical_aspect_ratio": (1.0, 3.0), "min_dimension_m": 8.0},
    "loading_dock": {"label": "Loading Dock", "typical_area_sqm": (25, 60), "typical_aspect_ratio": (1.5, 3.0), "min_dimension_m": 4.0},
    "retail_floor": {"label": "Retail Sales Floor", "typical_area_sqm": (40, 200), "typical_aspect_ratio": (1.0, 2.0), "min_dimension_m": 5.0},
    "plot": {"label": "Generic Plot", "typical_area_sqm": (100, 300), "typical_aspect_ratio": (1.0, 2.0), "min_dimension_m": 6.0},
}


class StructureTemplate(TypedDict):
    label: str
    typical_site_sqm: tuple[float, float]
    default_coverage_ratio: float
    default_setback_m: float
    zone_mix: list[tuple[str, int]]  # (zone_type, count)


STRUCTURE_TEMPLATES: dict[str, StructureTemplate] = {
    "residential_2bhk": {
        "label": "2BHK Residential House",
        "typical_site_sqm": (120, 200),
        "default_coverage_ratio": 0.6,
        "default_setback_m": 1.5,
        "zone_mix": [("master_bedroom", 1), ("bedroom", 1), ("living_room", 1), ("kitchen", 1), ("bathroom", 2), ("balcony", 1)],
    },
    "residential_3bhk": {
        "label": "3BHK Residential House",
        "typical_site_sqm": (180, 300),
        "default_coverage_ratio": 0.6,
        "default_setback_m": 1.5,
        "zone_mix": [("master_bedroom", 1), ("bedroom", 2), ("living_room", 1), ("dining", 1), ("kitchen", 1), ("bathroom", 3), ("balcony", 2), ("parking", 1)],
    },
    "small_office": {
        "label": "Small Office",
        "typical_site_sqm": (150, 400),
        "default_coverage_ratio": 0.75,
        "default_setback_m": 3.0,
        "zone_mix": [("reception", 1), ("office_cabin", 3), ("open_workstation_bay", 1), ("conference_room", 1), ("bathroom", 2)],
    },
    "retail_shop": {
        "label": "Retail Shop",
        "typical_site_sqm": (80, 250),
        "default_coverage_ratio": 0.85,
        "default_setback_m": 1.0,
        "zone_mix": [("retail_floor", 1), ("warehouse_bay", 1), ("bathroom", 1)],
    },
    "warehouse": {
        "label": "Warehouse / Godown",
        "typical_site_sqm": (1000, 5000),
        "default_coverage_ratio": 0.8,
        "default_setback_m": 6.0,
        "zone_mix": [("warehouse_bay", 1), ("loading_dock", 2), ("office_cabin", 1), ("bathroom", 1)],
    },
}


def suggest_zone_size(zone_type: str) -> tuple[float, float]:
    """Return a reasonable (width, height) in meters for a zone type, using
    the midpoint of the market-average area range and a mid aspect ratio."""
    spec = ZONE_TYPE_LIBRARY.get(zone_type)
    if not spec:
        return (4.0, 4.0)
    lo, hi = spec["typical_area_sqm"]
    area = (lo + hi) / 2
    ar_lo, ar_hi = spec["typical_aspect_ratio"]
    ar = (ar_lo + ar_hi) / 2
    # area = w*h, w = ar*h  =>  area = ar*h^2
    height = max((area / ar) ** 0.5, spec["min_dimension_m"])
    width = max(area / height, spec["min_dimension_m"])
    return (round(width, 2), round(height, 2))


def knowledge_base_context_for_llm() -> str:
    """Render a compact text table the LLM can use as grounding context."""
    lines = ["Zone type | typical area (sqm) | typical aspect ratio | min dimension (m)"]
    for key, spec in ZONE_TYPE_LIBRARY.items():
        lo, hi = spec["typical_area_sqm"]
        arlo, arhi = spec["typical_aspect_ratio"]
        lines.append(f"{key} | {lo}-{hi} | {arlo}-{arhi} | {spec['min_dimension_m']}")
    lines.append("")
    lines.append("Structure templates | typical site (sqm) | default coverage | default setback (m) | zone mix")
    for key, t in STRUCTURE_TEMPLATES.items():
        lo, hi = t["typical_site_sqm"]
        mix = ", ".join(f"{n}x {z}" for z, n in t["zone_mix"])
        lines.append(f"{key} | {lo}-{hi} | {t['default_coverage_ratio']} | {t['default_setback_m']} | {mix}")
    return "\n".join(lines)
