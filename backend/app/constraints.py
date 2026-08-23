"""
Constraint engine.

Evaluates global and per-zone constraints against a Project and reports
violations. Where a fix is unambiguous and safe (e.g. nudging a zone back
inside the site after a resize), it can auto-correct; everything else is
surfaced as a violation for the user (or the LLM, in a follow-up turn) to
resolve via chat or the control panel.

Kept dependency-free and pure (Project in, (Project, violations) out) so it
is trivially unit-testable and so the same engine can run after either a
chat-driven edit or a slider drag from the control panel.
"""
from __future__ import annotations

from typing import List, Tuple

from .models import Constraint, ConstraintRule, ConstraintViolation, Project, Zone


def _clamp_zone_to_site(zone: Zone, site_w: float, site_h: float) -> bool:
    """Nudge a zone fully inside [0,site_w] x [0,site_h]. Returns True if changed."""
    changed = False
    zone.shape.width = min(zone.shape.width, site_w)
    zone.shape.height = min(zone.shape.height, site_h)
    if zone.shape.x < 0:
        zone.shape.x = 0.0
        changed = True
    if zone.shape.y < 0:
        zone.shape.y = 0.0
        changed = True
    if zone.shape.x + zone.shape.width > site_w:
        zone.shape.x = round(site_w - zone.shape.width, 3)
        changed = True
    if zone.shape.y + zone.shape.height > site_h:
        zone.shape.y = round(site_h - zone.shape.height, 3)
        changed = True
    return changed


def _rects_overlap(a: Zone, b: Zone) -> bool:
    ax0, ay0, ax1, ay1 = a.shape.x, a.shape.y, a.shape.x + a.shape.width, a.shape.y + a.shape.height
    bx0, by0, bx1, by1 = b.shape.x, b.shape.y, b.shape.x + b.shape.width, b.shape.y + b.shape.height
    return ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1


def _check_zone_constraint(zone: Zone, c: Constraint) -> ConstraintViolation | None:
    area = zone.shape.area
    w, h = zone.shape.width, zone.shape.height
    if c.rule == ConstraintRule.MIN_AREA and isinstance(c.value, (int, float)) and area < c.value:
        return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="error",
                                    message=f"{zone.name}: area {area} sqm is below minimum {c.value} sqm")
    if c.rule == ConstraintRule.MAX_AREA and isinstance(c.value, (int, float)) and area > c.value:
        return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="error",
                                    message=f"{zone.name}: area {area} sqm exceeds maximum {c.value} sqm")
    if c.rule == ConstraintRule.MIN_WIDTH and isinstance(c.value, (int, float)) and w < c.value:
        return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="error",
                                    message=f"{zone.name}: width {w} m is below minimum {c.value} m")
    if c.rule == ConstraintRule.MIN_HEIGHT and isinstance(c.value, (int, float)) and h < c.value:
        return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="error",
                                    message=f"{zone.name}: depth {h} m is below minimum {c.value} m")
    if c.rule == ConstraintRule.MAX_WIDTH and isinstance(c.value, (int, float)) and w > c.value:
        return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="warning",
                                    message=f"{zone.name}: width {w} m exceeds maximum {c.value} m")
    if c.rule == ConstraintRule.MAX_HEIGHT and isinstance(c.value, (int, float)) and h > c.value:
        return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="warning",
                                    message=f"{zone.name}: depth {h} m exceeds maximum {c.value} m")
    if c.rule == ConstraintRule.ASPECT_RATIO_RANGE and isinstance(c.value, list) and len(c.value) == 2:
        ar = w / h if h else 0
        lo, hi = c.value
        if not (lo <= ar <= hi):
            return ConstraintViolation(zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="warning",
                                        message=f"{zone.name}: aspect ratio {ar:.2f} outside allowed [{lo}, {hi}]")
    return None


def evaluate(project: Project, auto_fix: bool = True) -> Tuple[Project, List[ConstraintViolation]]:
    violations: List[ConstraintViolation] = []
    site_w, site_h = project.site.width, project.site.height

    # 1. Keep every zone inside the site boundary (always-on, auto-fixed).
    for zone in project.zones:
        if zone.locked:
            continue
        if _clamp_zone_to_site(zone, site_w, site_h):
            violations.append(ConstraintViolation(
                zone_id=zone.id, constraint_id="builtin-bounds", rule=ConstraintRule.NO_OVERLAP,
                severity="warning", auto_fixed=True,
                message=f"{zone.name}: repositioned to stay within the site boundary",
            ))

    # 2. Non-overlap between zones (always-on, reported not auto-fixed —
    #    resolving overlap automatically would require a full layout solver,
    #    which is out of scope for this first cut).
    for i, a in enumerate(project.zones):
        for b in project.zones[i + 1:]:
            if _rects_overlap(a, b):
                violations.append(ConstraintViolation(
                    zone_id=a.id, constraint_id="builtin-overlap", rule=ConstraintRule.NO_OVERLAP,
                    severity="error", message=f"{a.name} overlaps {b.name}",
                ))

    # 3. Per-zone constraints.
    for zone in project.zones:
        for c in zone.constraints:
            v = _check_zone_constraint(zone, c)
            if v:
                violations.append(v)

    # 4. Global constraints.
    total_zone_area = sum(z.shape.area for z in project.zones)
    site_area = site_w * site_h
    for c in project.constraints_global:
        if c.rule == ConstraintRule.MAX_COVERAGE_RATIO and isinstance(c.value, (int, float)):
            ratio = total_zone_area / site_area if site_area else 0
            if ratio > c.value:
                violations.append(ConstraintViolation(
                    zone_id=None, constraint_id=c.id, rule=c.rule, severity="error",
                    message=f"Built coverage {ratio:.0%} exceeds the maximum allowed {c.value:.0%}",
                ))
        elif c.rule == ConstraintRule.MIN_SETBACK and isinstance(c.value, (int, float)):
            setback = c.value
            for zone in project.zones:
                x0, y0 = zone.shape.x, zone.shape.y
                x1, y1 = x0 + zone.shape.width, y0 + zone.shape.height
                if x0 < setback or y0 < setback or (site_w - x1) < setback or (site_h - y1) < setback:
                    violations.append(ConstraintViolation(
                        zone_id=zone.id, constraint_id=c.id, rule=c.rule, severity="warning",
                        message=f"{zone.name} is within the {setback} m mandatory setback from the site edge",
                    ))

    return project, violations


def coverage_summary(project: Project) -> dict:
    site_area = project.site.width * project.site.height
    built = sum(z.shape.area for z in project.zones)
    return {
        "site_area_sqm": round(site_area, 2),
        "built_area_sqm": round(built, 2),
        "coverage_ratio": round(built / site_area, 4) if site_area else 0.0,
        "zone_count": len(project.zones),
    }
