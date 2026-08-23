"""Applies a list of `llm.Action`s to a `Project` in place."""
from __future__ import annotations

from typing import List

from .knowledge_base import STRUCTURE_TEMPLATES, ZONE_TYPE_LIBRARY, suggest_zone_size
from .layout_packer import pack_new_zones
from .llm import Action
from .models import Constraint, ConstraintRule, Project, Shape, Zone


def _find_zone(project: Project, action: Action) -> Zone | None:
    if action.zone_id:
        z = project.zone_by_id(action.zone_id)
        if z:
            return z
    if action.zone_name:
        for z in project.zones:
            if z.name.lower() == action.zone_name.lower():
                return z
    if action.zone_type:
        for z in project.zones:
            if z.type == action.zone_type:
                return z
    return None


def _next_zone_name(project: Project, zone_type: str) -> str:
    label = ZONE_TYPE_LIBRARY.get(zone_type, {}).get("label", zone_type.replace("_", " ").title())
    count = len([z for z in project.zones if z.type == zone_type])
    return label if count == 0 else f"{label} {count + 1}"


def _upsert_global_constraint(project: Project, rule: ConstraintRule, value, unit: str | None):
    existing = next((c for c in project.constraints_global if c.rule == rule), None)
    if existing:
        existing.value = value
        existing.unit = unit
        existing.source = "user"
    else:
        project.constraints_global.append(Constraint(rule=rule, value=value, unit=unit, source="user"))


def apply_actions(project: Project, actions: List[Action]) -> List[str]:
    """Returns a list of short human-readable notes about what happened (for logging/debug)."""
    notes: List[str] = []

    for action in actions:
        if action.action == "set_site":
            if action.site_width:
                project.site.width = action.site_width
            if action.site_height:
                project.site.height = action.site_height
            notes.append(f"site set to {project.site.width}x{project.site.height} m")

        elif action.action == "set_structure_type":
            project.structure_type = action.structure_type
            notes.append(f"structure_type set to {action.structure_type}")

        elif action.action == "rename_project":
            if action.name:
                project.name = action.name

        elif action.action == "apply_template":
            st = action.structure_type or project.structure_type
            template = STRUCTURE_TEMPLATES.get(st) if st else None
            if not template:
                notes.append(f"unknown structure_type '{st}', skipped apply_template")
                continue
            project.structure_type = st
            new_zones: List[Zone] = []
            for zone_type, count in template["zone_mix"]:
                for _ in range(count):
                    w, h = suggest_zone_size(zone_type)
                    new_zones.append(Zone(
                        name=_next_zone_name_for_batch(project, new_zones, zone_type),
                        type=zone_type,
                        shape=Shape(width=w, height=h),
                    ))
            existing_setback = next((c.value for c in project.constraints_global if c.rule == ConstraintRule.MIN_SETBACK), None)
            inset = existing_setback if isinstance(existing_setback, (int, float)) else template["default_setback_m"]
            pack_new_zones(project.zones, new_zones, project.site.width, project.site.height, inset=inset)
            project.zones.extend(new_zones)
            # seed sensible global defaults if the user hasn't set them explicitly yet
            if not any(c.rule == ConstraintRule.MAX_COVERAGE_RATIO for c in project.constraints_global):
                project.constraints_global.append(Constraint(
                    rule=ConstraintRule.MAX_COVERAGE_RATIO, value=template["default_coverage_ratio"], source="default"))
            if not any(c.rule == ConstraintRule.MIN_SETBACK for c in project.constraints_global):
                project.constraints_global.append(Constraint(
                    rule=ConstraintRule.MIN_SETBACK, value=template["default_setback_m"], unit="m", source="default"))
            notes.append(f"applied template {st}: added {len(new_zones)} zones")

        elif action.action == "add_zone":
            zone_type = action.zone_type or "plot"
            w, h = action.width, action.height
            if not (w and h):
                sw, sh = suggest_zone_size(zone_type)
                w, h = w or sw, h or sh
            name = action.zone_name or _next_zone_name(project, zone_type)
            zone = Zone(name=name, type=zone_type, shape=Shape(width=w, height=h))
            if action.x is not None and action.y is not None:
                zone.shape.x, zone.shape.y = action.x, action.y
            else:
                setback = next((c.value for c in project.constraints_global if c.rule == ConstraintRule.MIN_SETBACK), 0.0)
                inset = setback if isinstance(setback, (int, float)) else 0.0
                pack_new_zones(project.zones, [zone], project.site.width, project.site.height, inset=inset)
            project.zones.append(zone)
            notes.append(f"added zone {name}")

        elif action.action == "update_zone":
            zone = _find_zone(project, action)
            if not zone:
                notes.append("update_zone: target not found")
                continue
            if action.name:
                zone.name = action.name
            if action.width is not None:
                zone.shape.width = action.width
            if action.height is not None:
                zone.shape.height = action.height
            if action.x is not None:
                zone.shape.x = action.x
            if action.y is not None:
                zone.shape.y = action.y
            notes.append(f"updated zone {zone.name}")

        elif action.action == "remove_zone":
            zone = _find_zone(project, action)
            if zone:
                project.zones = [z for z in project.zones if z.id != zone.id]
                notes.append(f"removed zone {zone.name}")
            else:
                notes.append("remove_zone: target not found")

        elif action.action == "set_global_constraint" and action.rule and action.value is not None:
            _upsert_global_constraint(project, action.rule, action.value, action.unit)
            notes.append(f"global constraint {action.rule} = {action.value}")

        elif action.action == "set_zone_constraint" and action.rule and action.value is not None:
            zone = _find_zone(project, action)
            if zone:
                existing = next((c for c in zone.constraints if c.rule == action.rule), None)
                if existing:
                    existing.value = action.value
                    existing.unit = action.unit
                else:
                    zone.constraints.append(Constraint(rule=action.rule, value=action.value, unit=action.unit, source="user"))
                notes.append(f"zone constraint on {zone.name}: {action.rule} = {action.value}")
            else:
                notes.append("set_zone_constraint: target zone not found")

    return notes


def _next_zone_name_for_batch(project: Project, batch_so_far: List[Zone], zone_type: str) -> str:
    label = ZONE_TYPE_LIBRARY.get(zone_type, {}).get("label", zone_type.replace("_", " ").title())
    count = len([z for z in project.zones if z.type == zone_type]) + len([z for z in batch_so_far if z.type == zone_type])
    return label if count == 0 else f"{label} {count + 1}"
