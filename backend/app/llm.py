"""
Natural-language -> structured layout actions.

Two paths:

  1. `ANTHROPIC_API_KEY` is set -> we call Claude with a tool ("apply_layout_actions")
     describing every mutation the app supports, grounded with the market-average
     knowledge base and the current project state. Claude decides what the user
     wants and returns a list of typed actions plus a short natural-language reply.

  2. No API key -> `fallback_parse` handles a useful subset of phrasing with
     regex, so the tool remains usable offline / without configuring a key.
     It always tells the user its understanding is limited in this mode.

Either path returns the same `(actions, reply_text, used_llm)` shape, so the
rest of the backend never needs to know which path ran.
"""
from __future__ import annotations

import json
import os
import re
from typing import List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from .knowledge_base import STRUCTURE_TEMPLATES, ZONE_TYPE_LIBRARY, knowledge_base_context_for_llm, suggest_zone_size
from .models import ConstraintRule, Project

ActionType = Literal[
    "set_site", "set_structure_type", "apply_template",
    "add_zone", "update_zone", "remove_zone",
    "set_global_constraint", "set_zone_constraint", "rename_project",
]


class Action(BaseModel):
    action: ActionType
    # add_zone / update_zone / remove_zone / set_zone_constraint
    zone_id: Optional[str] = None
    zone_name: Optional[str] = None
    zone_type: Optional[str] = None
    x: Optional[float] = None
    y: Optional[float] = None
    width: Optional[float] = None
    height: Optional[float] = None
    # set_site
    site_width: Optional[float] = None
    site_height: Optional[float] = None
    # set_structure_type / apply_template
    structure_type: Optional[str] = None
    # constraints
    rule: Optional[ConstraintRule] = None
    value: Optional[float | List[float]] = None
    unit: Optional[str] = None
    # rename_project
    name: Optional[str] = None


TOOL_SCHEMA = {
    "name": "apply_layout_actions",
    "description": "Apply one or more structured edits to the current civil-layout project.",
    "input_schema": {
        "type": "object",
        "properties": {
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": list(ActionType.__args__)},
                        "zone_id": {"type": "string", "description": "Target an existing zone by id (preferred when known)."},
                        "zone_name": {"type": "string", "description": "Human name for a new zone, or to match an existing zone by name if zone_id unknown."},
                        "zone_type": {"type": "string", "enum": list(ZONE_TYPE_LIBRARY.keys()), "description": "Zone type key from the knowledge base."},
                        "x": {"type": "number"}, "y": {"type": "number"},
                        "width": {"type": "number"}, "height": {"type": "number"},
                        "site_width": {"type": "number"}, "site_height": {"type": "number"},
                        "structure_type": {"type": "string", "enum": list(STRUCTURE_TEMPLATES.keys())},
                        "rule": {"type": "string", "enum": [r.value for r in ConstraintRule]},
                        "value": {"description": "Number, or [min,max] for aspect_ratio_range."},
                        "unit": {"type": "string"},
                        "name": {"type": "string"},
                    },
                    "required": ["action"],
                },
            },
            "reply": {"type": "string", "description": "A short, friendly explanation of what you did (or a clarifying question if the request was ambiguous), for display in the chat panel."},
        },
        "required": ["actions", "reply"],
    },
}


SYSTEM_PROMPT = """You are the layout-design assistant inside GeoLayout, a civil construction \
layout tool. You translate the user's natural-language request into structured actions on a \
rectangular-zone project (a site with named zones like bedroom/kitchen/parking/office_cabin/etc).

Rules:
- Always ground sizes/shapes in the supplied market-average knowledge base unless the user gives explicit numbers.
- If the user names a structure type (e.g. "3bhk house", "small office", "warehouse"), prefer `apply_template` \
  which expands the template's zone_mix into add_zone actions server-side — so for that case just emit a single \
  `apply_template` action (plus `set_site` first if a site size was given).
- For one-off zone requests, use `add_zone`/`update_zone`/`remove_zone`.
- Use `set_global_constraint` for site-wide rules (min_setback, max_coverage_ratio) and `set_zone_constraint` \
  for a single zone's rule (min_area, max_area, min_width, min_height, max_width, max_height, aspect_ratio_range). \
  When the user says "every bedroom" or similar, emit one set_zone_constraint action per matching zone.
- Do not invent zone ids; when editing an existing zone use zone_id from the project state if you can identify \
  it, else zone_name to match by name.
- Keep `reply` short (1-3 sentences), concrete about what changed, and ask a clarifying question there (with no \
  actions) if the request is genuinely ambiguous.

Market-average knowledge base:
{kb}

Current project state (JSON):
{state}
"""


def _anthropic_client():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic  # local import: optional dependency until a key is configured
    except ImportError:
        return None
    return anthropic.Anthropic(api_key=api_key)


def interpret_chat(project: Project, message: str) -> Tuple[List[Action], str, bool]:
    client = _anthropic_client()
    if client is None:
        actions, reply = fallback_parse(message, project)
        return actions, reply, False

    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")
    system = SYSTEM_PROMPT.format(
        kb=knowledge_base_context_for_llm(),
        state=project.model_dump_json(indent=None, exclude={"chat_history"}),
    )
    try:
        resp = client.messages.create(
            model=model,
            max_tokens=1500,
            system=system,
            tools=[TOOL_SCHEMA],
            tool_choice={"type": "tool", "name": "apply_layout_actions"},
            messages=[{"role": "user", "content": message}],
        )
        for block in resp.content:
            if block.type == "tool_use" and block.name == "apply_layout_actions":
                raw_actions = block.input.get("actions", [])
                reply = block.input.get("reply", "Done.")
                actions = [Action(**a) for a in raw_actions]
                return actions, reply, True
        return [], "I couldn't work out an edit from that — could you rephrase?", True
    except Exception as exc:  # network/auth/parsing errors -> degrade gracefully
        actions, reply = fallback_parse(message, project)
        reply = f"(LLM call failed: {exc}; used offline parser instead) " + reply
        return actions, reply, False


# ---------------------------------------------------------------------------
# Offline fallback parser — handles a useful subset of phrasing without a key.
# ---------------------------------------------------------------------------

_STRUCTURE_ALIASES = {
    "3bhk": "residential_3bhk", "3 bhk": "residential_3bhk", "3-bhk": "residential_3bhk",
    "2bhk": "residential_2bhk", "2 bhk": "residential_2bhk", "2-bhk": "residential_2bhk",
    "office": "small_office", "small office": "small_office",
    "shop": "retail_shop", "retail": "retail_shop", "retail shop": "retail_shop", "store": "retail_shop",
    "warehouse": "warehouse", "godown": "warehouse",
}

_ZONE_ALIASES = {
    "master bedroom": "master_bedroom", "bedroom": "bedroom", "room": "bedroom",
    "living room": "living_room", "hall": "living_room", "kitchen": "kitchen",
    "dining": "dining", "dining room": "dining", "bathroom": "bathroom", "toilet": "bathroom",
    "study": "study", "office": "study", "balcony": "balcony", "parking": "parking",
    "garage": "parking", "garden": "garden", "lawn": "garden", "cabin": "office_cabin",
    "workstation": "open_workstation_bay", "conference room": "conference_room",
    "reception": "reception", "lobby": "reception", "warehouse": "warehouse_bay",
    "loading dock": "loading_dock", "retail floor": "retail_floor", "shop floor": "retail_floor",
    "plot": "plot",
}

_SITE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:x|by|\*)\s*(\d+(?:\.\d+)?)\s*(m|meter|metre|sqm)?")
_AREA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*sq\s*m|(\d+(?:\.\d+)?)\s*sqm|(\d+(?:\.\d+)?)\s*square\s*met")
_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)")


def _match_zone_type(text: str) -> Optional[str]:
    for alias, key in sorted(_ZONE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if alias in text:
            return key
    return None


def _match_structure_type(text: str) -> Optional[str]:
    for alias, key in sorted(_STRUCTURE_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if alias in text:
            return key
    return None


def fallback_parse(message: str, project: Project) -> Tuple[List[Action], str]:
    text = message.lower().strip()
    actions: List[Action] = []
    prefix = "[offline mode — no ANTHROPIC_API_KEY configured, using simplified parsing] "

    site_match = _SITE_RE.search(text)
    structure_type = _match_structure_type(text)

    if any(w in text for w in ("create", "design", "start", "new project", "build")) and (structure_type or site_match):
        if site_match:
            w, h = float(site_match.group(1)), float(site_match.group(2))
            actions.append(Action(action="set_site", site_width=w, site_height=h))
        if structure_type:
            actions.append(Action(action="set_structure_type", structure_type=structure_type))
            actions.append(Action(action="apply_template", structure_type=structure_type))
            label = STRUCTURE_TEMPLATES[structure_type]["label"]
            reply = f"{prefix}Set up a {label}" + (f" on a {site_match.group(1)}x{site_match.group(2)} m site." if site_match else " on the default site size.")
            return actions, reply
        reply = f"{prefix}Resized the site to {site_match.group(1)} x {site_match.group(2)} m."
        return actions, reply

    if any(w in text for w in ("remove", "delete")):
        zt = _match_zone_type(text)
        target = None
        if zt:
            target = next((z for z in project.zones if z.type == zt), None)
        if not target:
            for z in project.zones:
                if z.name.lower() in text:
                    target = z
                    break
        if target:
            actions.append(Action(action="remove_zone", zone_id=target.id))
            return actions, f"{prefix}Removed {target.name}."
        return actions, f"{prefix}I couldn't identify which zone to remove — try naming it exactly, e.g. 'remove Bedroom 2'."

    if any(w in text for w in ("add", "create", "insert")):
        zt = _match_zone_type(text)
        if zt:
            w, h = suggest_zone_size(zt)
            area_match = _AREA_RE.search(text)
            if area_match:
                area = float(next(g for g in area_match.groups() if g))
                ratio = w / h
                h = round((area / ratio) ** 0.5, 2)
                w = round(area / h, 2)
            label = ZONE_TYPE_LIBRARY[zt]["label"]
            existing_count = len([z for z in project.zones if z.type == zt])
            name = label if existing_count == 0 else f"{label} {existing_count + 1}"
            actions.append(Action(action="add_zone", zone_type=zt, zone_name=name, width=w, height=h))
            return actions, f"{prefix}Added {name} ({w}m x {h}m, {round(w*h,1)} sqm — market-average size)."
        return actions, f"{prefix}I couldn't tell what type of zone to add — try e.g. 'add a bedroom'."

    if "setback" in text:
        n = _NUM_RE.search(text)
        if n:
            actions.append(Action(action="set_global_constraint", rule=ConstraintRule.MIN_SETBACK, value=float(n.group(1)), unit="m"))
            return actions, f"{prefix}Set the global minimum setback to {n.group(1)} m from every site edge."

    if "coverage" in text:
        n = _NUM_RE.search(text)
        if n:
            val = float(n.group(1))
            val = val / 100 if val > 1 else val
            actions.append(Action(action="set_global_constraint", rule=ConstraintRule.MAX_COVERAGE_RATIO, value=val))
            return actions, f"{prefix}Set the global maximum coverage ratio to {val:.0%}."

    if ("min area" in text or "minimum area" in text) :
        zt = _match_zone_type(text)
        n = _NUM_RE.search(text)
        if zt and n:
            target = next((z for z in project.zones if z.type == zt), None)
            if target:
                actions.append(Action(action="set_zone_constraint", zone_id=target.id, rule=ConstraintRule.MIN_AREA, value=float(n.group(1)), unit="sqm"))
                return actions, f"{prefix}Set minimum area for {target.name} to {n.group(1)} sqm."

    return actions, (
        f"{prefix}I didn't fully understand that. I can: create a project ('design a 3bhk house on a 12x15m site'), "
        "add/remove zones ('add a bedroom', 'remove kitchen'), or set constraints ('set setback to 2m', "
        "'set max coverage to 60%'). Configure ANTHROPIC_API_KEY for full natural-language understanding."
    )
