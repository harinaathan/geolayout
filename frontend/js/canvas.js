// SVG renderer for the site + zones — the "detailed output screen".
// Supports click-to-select, drag-to-move and a corner handle to resize the
// selected zone directly on the canvas, in addition to the numeric controls
// in the control panel. Both paths write through the same commitZoneChange.

import { api } from "./api.js";
import { store } from "./state.js";

const SVG_NS = "http://www.w3.org/2000/svg";

// Broad palette by zone type so related zones read as the same "kind" at a
// glance without needing a legend for every individual type.
const TYPE_COLOR = {
  master_bedroom: "#7c9cf2", bedroom: "#7c9cf2", living_room: "#f2b56b",
  kitchen: "#f28b6b", dining: "#f2c96b", bathroom: "#6bc9f2", study: "#8ecf8f",
  balcony: "#c9e07a", parking: "#a3a8b5", garden: "#7bc47f",
  office_cabin: "#7c9cf2", open_workstation_bay: "#f2b56b", conference_room: "#f28b6b",
  reception: "#8ecf8f", warehouse_bay: "#a3a8b5", loading_dock: "#c9946b",
  retail_floor: "#f2b56b", plot: "#b7bdc9",
};

function colorFor(type) {
  return TYPE_COLOR[type] || "#9aa0ab";
}

export class LayoutCanvas {
  constructor(container) {
    this.container = container;
    this.svg = document.createElementNS(SVG_NS, "svg");
    this.svg.setAttribute("class", "layout-svg");
    container.appendChild(this.svg);
    this.drag = null; // { mode: 'move'|'resize', zoneId, startX, startY, orig }
    this.scale = 20; // px per meter, recomputed on render to fit

    this.svg.addEventListener("mousedown", (e) => this._onMouseDown(e));
    window.addEventListener("mousemove", (e) => this._onMouseMove(e));
    window.addEventListener("mouseup", () => this._onMouseUp());

    store.subscribe(() => this.render());
  }

  _toSvgPoint(evt) {
    const rect = this.svg.getBoundingClientRect();
    return { x: (evt.clientX - rect.left) / this.scale, y: (evt.clientY - rect.top) / this.scale };
  }

  _onMouseDown(e) {
    const target = e.target.closest("[data-zone-id]");
    if (!target) {
      store.selectZone(null);
      return;
    }
    const zoneId = target.getAttribute("data-zone-id");
    const project = store.get().project;
    const zone = project?.zones.find((z) => z.id === zoneId);
    if (!zone) return;
    store.selectZone(zoneId);
    const mode = e.target.getAttribute("data-handle") === "resize" ? "resize" : "move";
    if (zone.locked) return;
    const pt = this._toSvgPoint(e);
    this.drag = { mode, zoneId, startX: pt.x, startY: pt.y, orig: { ...zone.shape } };
    e.preventDefault();
  }

  _onMouseMove(e) {
    if (!this.drag) return;
    const project = store.get().project;
    const zone = project?.zones.find((z) => z.id === this.drag.zoneId);
    if (!zone) return;
    const pt = this._toSvgPoint(e);
    const dx = pt.x - this.drag.startX;
    const dy = pt.y - this.drag.startY;
    if (this.drag.mode === "move") {
      zone.shape.x = round2(Math.max(0, this.drag.orig.x + dx));
      zone.shape.y = round2(Math.max(0, this.drag.orig.y + dy));
    } else {
      zone.shape.width = round2(Math.max(0.5, this.drag.orig.width + dx));
      zone.shape.height = round2(Math.max(0.5, this.drag.orig.height + dy));
    }
    this.render(); // optimistic local redraw while dragging
  }

  async _onMouseUp() {
    if (!this.drag) return;
    const { zoneId } = this.drag;
    this.drag = null;
    const project = store.get().project;
    const zone = project?.zones.find((z) => z.id === zoneId);
    if (!zone) return;
    try {
      const result = await api.updateZone(project.id, zoneId, {
        x: zone.shape.x, y: zone.shape.y, width: zone.shape.width, height: zone.shape.height,
      });
      store.applyProjectResult(result);
    } catch (err) {
      store.set({ lastError: String(err.message || err) });
    }
  }

  render() {
    const { project, selectedZoneId } = store.get();
    this.svg.innerHTML = "";
    if (!project) return;

    const site = project.site;
    const padding = 2; // meters of margin drawn around the site

    // Keep the drawing centered in the space actually visible to the left
    // of the (floating, inlaid) right dock, not the full window width —
    // otherwise the dock permanently covers part of the site.
    const dock = document.getElementById("right-dock");
    const dockVisible = dock && !dock.classList.contains("collapsed");
    const dockWidth = dockVisible ? dock.getBoundingClientRect().width + 32 : 0;
    const availW = (this.container.clientWidth || 800) - dockWidth;
    const availH = this.container.clientHeight || 600;
    const scaleX = availW / (site.width + padding * 2);
    const scaleY = availH / (site.height + padding * 2);
    this.scale = Math.max(2, Math.min(scaleX, scaleY, 60));

    const w = (site.width + padding * 2) * this.scale;
    const h = (site.height + padding * 2) * this.scale;
    this.svg.setAttribute("width", w);
    this.svg.setAttribute("height", h);
    this.svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
    this.svg.style.left = `${Math.max(16, (availW - w) / 2)}px`;
    this.svg.style.top = `${Math.max(16, (availH - h) / 2)}px`;

    const g = document.createElementNS(SVG_NS, "g");
    g.setAttribute("transform", `translate(${padding * this.scale}, ${padding * this.scale})`);
    this.svg.appendChild(g);

    this._drawGrid(g, site);
    this._drawSiteBoundary(g, site);
    for (const zone of project.zones) {
      this._drawZone(g, zone, zone.id === selectedZoneId);
    }
  }

  _drawGrid(g, site) {
    const step = this.scale >= 12 ? 1 : this.scale >= 6 ? 5 : 10; // meters per grid line, adaptive
    const grid = document.createElementNS(SVG_NS, "g");
    grid.setAttribute("class", "grid");
    for (let x = 0; x <= site.width + 0.001; x += step) {
      grid.appendChild(line(x * this.scale, 0, x * this.scale, site.height * this.scale));
    }
    for (let y = 0; y <= site.height + 0.001; y += step) {
      grid.appendChild(line(0, y * this.scale, site.width * this.scale, y * this.scale));
    }
    g.appendChild(grid);
  }

  _drawSiteBoundary(g, site) {
    const rect = document.createElementNS(SVG_NS, "rect");
    rect.setAttribute("x", 0);
    rect.setAttribute("y", 0);
    rect.setAttribute("width", site.width * this.scale);
    rect.setAttribute("height", site.height * this.scale);
    rect.setAttribute("class", "site-boundary");
    g.appendChild(rect);

    const label = document.createElementNS(SVG_NS, "text");
    label.setAttribute("x", 4);
    label.setAttribute("y", -8);
    label.setAttribute("class", "site-label");
    label.textContent = `Site: ${site.width} m x ${site.height} m`;
    g.appendChild(label);
  }

  _drawZone(g, zone, selected) {
    const s = zone.shape;
    const rect = document.createElementNS(SVG_NS, "rect");
    rect.setAttribute("x", s.x * this.scale);
    rect.setAttribute("y", s.y * this.scale);
    rect.setAttribute("width", s.width * this.scale);
    rect.setAttribute("height", s.height * this.scale);
    rect.setAttribute("fill", colorFor(zone.type));
    rect.setAttribute("class", "zone-rect" + (selected ? " selected" : "") + (zone.locked ? " locked" : ""));
    rect.setAttribute("data-zone-id", zone.id);
    g.appendChild(rect);

    if (s.width * this.scale > 40 && s.height * this.scale > 22) {
      const name = document.createElementNS(SVG_NS, "text");
      name.setAttribute("x", (s.x + s.width / 2) * this.scale);
      name.setAttribute("y", (s.y + s.height / 2) * this.scale - 4);
      name.setAttribute("class", "zone-label");
      name.setAttribute("data-zone-id", zone.id);
      name.textContent = zone.name;
      g.appendChild(name);

      const dims = document.createElementNS(SVG_NS, "text");
      dims.setAttribute("x", (s.x + s.width / 2) * this.scale);
      dims.setAttribute("y", (s.y + s.height / 2) * this.scale + 12);
      dims.setAttribute("class", "zone-dims");
      dims.setAttribute("data-zone-id", zone.id);
      dims.textContent = `${s.width}x${s.height}m (${(s.width * s.height).toFixed(1)} sqm)`;
      g.appendChild(dims);
    }

    if (selected && !zone.locked) {
      const handle = document.createElementNS(SVG_NS, "rect");
      const hs = 10;
      handle.setAttribute("x", (s.x + s.width) * this.scale - hs / 2);
      handle.setAttribute("y", (s.y + s.height) * this.scale - hs / 2);
      handle.setAttribute("width", hs);
      handle.setAttribute("height", hs);
      handle.setAttribute("class", "resize-handle");
      handle.setAttribute("data-zone-id", zone.id);
      handle.setAttribute("data-handle", "resize");
      g.appendChild(handle);
    }
  }
}

function line(x1, y1, x2, y2) {
  const el = document.createElementNS(SVG_NS, "line");
  el.setAttribute("x1", x1); el.setAttribute("y1", y1);
  el.setAttribute("x2", x2); el.setAttribute("y2", y2);
  return el;
}

function round2(n) {
  return Math.round(n * 100) / 100;
}
