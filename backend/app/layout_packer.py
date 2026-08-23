"""
Minimal shelf-packing auto-placement for newly added zones.

Not a real layout optimizer — it just finds non-overlapping positions for
zones that don't have an explicit (x, y) yet, packing left-to-right,
top-to-bottom in "shelf" rows below whatever is already placed. Good enough
for a first cut; a proper adjacency-aware solver is a natural v2.
"""
from __future__ import annotations

from typing import List

from .models import Zone

GAP = 0.3  # meters between zones


def _existing_max_y(zones: List[Zone]) -> float:
    return max((z.shape.y + z.shape.height for z in zones), default=0.0)


def pack_new_zones(existing: List[Zone], new_zones: List[Zone], site_w: float, site_h: float, inset: float = 0.0) -> None:
    """Mutates new_zones' shape.x / shape.y in place.

    `inset` keeps the packed area clear of the site edges by that many
    meters — pass the project's mandatory setback (if any) so a freshly
    applied template doesn't immediately violate it.
    """
    start_x = inset
    start_y = max(_existing_max_y(existing) + (GAP if existing else 0.0), inset)
    cursor_x = start_x
    cursor_y = start_y
    row_height = 0.0
    usable_w = max(site_w - inset, 1.0)

    for zone in new_zones:
        w, h = zone.shape.width, zone.shape.height
        if cursor_x + w > inset + usable_w and cursor_x > start_x:
            # wrap to next row
            cursor_x = start_x
            cursor_y += row_height + GAP
            row_height = 0.0
        zone.shape.x = round(cursor_x, 2)
        zone.shape.y = round(cursor_y, 2)
        cursor_x += w + GAP
        row_height = max(row_height, h)
