# GeoLayout — first cut

A locally-running tool for sketching civil construction layouts (a house, a small
office, a shop, a warehouse...) from natural-language chat, with every
generated parameter exposed as a visually adjustable control, and constraints
you can define in plain English at the whole-project or single-zone level.

This is a first working cut, not a finished product — see **Known
limitations** below for what's deliberately left for v2.

## What's here

```
geolayout/
  backend/    Python (Starlette + Pydantic) API — layout data model, market-average
              knowledge base, constraint engine, chat -> structured-edits pipeline.
  frontend/   Zero-build vanilla JS (ES modules) UI — SVG canvas + chat panel +
              control panel. No npm install required to run it.
```

### Why this stack

- **Backend: Starlette, not FastAPI.** Starlette is the ASGI layer FastAPI is
  itself built on. Using it directly keeps the app to two hard dependencies
  (`starlette`, `pydantic`) plus `uvicorn` to run it — one less thing to
  install for a tool that's meant to just run on your machine.
- **Frontend: vanilla JS ES modules, no bundler.** The browser now runs ES
  modules natively, so there's no Vite/webpack/React toolchain to install,
  version, or rebuild — `uvicorn app.main:app` serves the API *and* the UI
  from one process/port. This keeps the first cut easy to run and easy to
  read end-to-end. If the project grows enough UI complexity to want React's
  component model, that's a clean swap later — the API contract in
  `frontend/js/api.js` wouldn't need to change.
- **LLM: Anthropic (Claude), optional.** Set `ANTHROPIC_API_KEY` and chat
  is handled by Claude via tool-use (see "How chat works" below). Without a
  key, a rule-based offline parser handles a useful subset of phrasing, so
  the tool still runs with zero external services.

## Running it

Requires Python 3.10+.

```bash
cd geolayout/backend
python3 -m venv .venv && source .venv/bin/activate   # optional but recommended
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-...   # optional — omit to run in offline mode
uvicorn app.main:app --reload --port 8420
```

Then open **http://localhost:8420** — that's it, frontend and API on one port.

Projects are saved to `backend/data/projects.json` as you work (created on
first run), so closing and reopening the tab picks up where you left off.

### Running the tests

```bash
cd geolayout/backend
pip install -r requirements.txt   # includes pytest
pytest
```

`tests/test_constraints.py` covers the constraint engine, the template/
action pipeline, and the offline NL parser — the parts of the system with
real logic to break.

## How it works

**Data model** (`backend/app/models.py`): a `Project` has a `Site`
(width/height in meters) and a flat list of `Zone`s (rooms / sub-regions —
same model for a bedroom, a parking bay, or a warehouse dock). Each zone is
an axis-aligned rectangle plus its own constraints; the project also carries
global constraints. Everything is meters/sqm internally.

**Knowledge base** (`backend/app/knowledge_base.py`): market-average size
ranges and aspect ratios for ~18 common zone types, plus 5 structure
templates (2BHK/3BHK house, small office, retail shop, warehouse) that
expand into a starter zone mix. This grounds both the LLM's suggestions and
the offline fallback parser, so "add a bedroom" always proposes a realistic
size rather than an arbitrary default.

**Constraint engine** (`backend/app/constraints.py`): runs after every edit
(chat-driven or from a slider). Zones are always kept inside the site
boundary (auto-fixed) and overlap is always checked (flagged, not
auto-fixed — resolving overlap automatically needs a real layout solver,
which is out of scope for this cut). User-defined rules — min/max area,
min/max width or depth, aspect-ratio range, minimum setback, maximum site
coverage — are evaluated and reported as violations with a clear message,
never silently dropped.

**Chat → structured edits** (`backend/app/llm.py`, `actions.py`): natural
language is turned into a list of typed actions (`add_zone`,
`update_zone`, `apply_template`, `set_global_constraint`, etc.) — either by
Claude via tool-use (grounded with the knowledge base + current project
state as context), or by a regex-based fallback parser when no API key is
set. Either path produces the same action list, which `actions.py` applies
to the project before the constraint engine re-evaluates it. This is also
why direct control-panel edits (drag a zone, move a slider) don't need the
LLM at all — they call the same underlying update endpoints.

**Frontend** (`frontend/js/`): `canvas.js` renders the site + zones to
scale as SVG, with click-to-select and direct drag-to-move / drag-to-resize
on the canvas itself. `controlPanel.js` is the other way to adjust the same
parameters: a global section (site size, coverage summary, global
constraints) plus zones grouped by type — each group aggregates (count +
total area) and expands on demand into individual zone cards, which drill
down further into every parameter (position, size, lock, per-zone
constraints). `chatPanel.js` is the NL entry point. All three talk through
one `state.js` store, so a chat edit, a slider drag, and a canvas drag all
converge on the same project state and re-render consistently. The chat +
control panel are docked together on the right, inlaid over the canvas
(collapsible, and resizable between the two via the drag handle between
them) rather than a hard sidebar — the canvas is the full "detailed output
screen" underneath.

## Try it

With no API key (offline parser):
- "design a 3bhk house on a 15x20m site"
- "add a bedroom" / "remove kitchen"
- "set global setback to 2m"
- "set kitchen minimum area to 9 sqm"

With `ANTHROPIC_API_KEY` set, phrasing can be much more flexible — e.g.
"make the site a bit bigger, say 22 by 16, and give me a small office
layout with two extra cabins" in one message.

## Known limitations (this is a first cut)

- **Rectangles only.** Zones and the site are axis-aligned rectangles — no
  polygons yet. Real GIS-sourced parcel boundaries (mentioned in the
  project brief as a future direction) will need polygon shapes and a
  proper geometry library; the `Shape` model is deliberately isolated in
  `models.py` so that's a contained change.
- **Auto-placement is a simple shelf packer**, not a real layout solver. It
  keeps new zones setback-aware and non-overlapping with what's already
  placed, but doesn't understand adjacency ("kitchen next to dining"),
  can push a group of zones past the far edge of the site (flagged as a
  setback violation for you to fix by dragging, rather than silently
  ignored), and doesn't auto-resolve overlap once zones are placed —
  overlap is always reported, never silently fixed.
- **No auth/multi-user.** Single local user, single machine, projects
  keyed by ID in one JSON file. Fine for local design work; would need a
  real datastore and access control before it's anything else.
- **No undo/redo yet.** Every edit is immediate and persisted.
- **Offline parser is intentionally limited** — it's a safety net for
  running without an API key, not a substitute for the LLM path.

## Natural next steps

1. Polygon zones + non-rectangular site boundaries.
2. A GIS import (GeoJSON/Shapefile) to seed the site boundary from a real
   parcel, per the project's long-term direction.
3. Undo/redo (the action-list architecture already used for chat edits
   would extend naturally to a command history).
4. A smarter placement/adjacency solver, so "kitchen next to dining" is
   something the tool can actually satisfy rather than just flag.
5. Export (PDF/DWG/SVG) of the finished layout.
