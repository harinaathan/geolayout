// The control plane: a global section (site + coverage summary + global
// constraints) and a zones section grouped by zone type — each group shows
// an aggregated rollup (count + total area) and expands on demand to
// individual zone cards, which in turn drill down into every adjustable
// parameter (position, size, lock, per-zone constraints).
import { api } from "./api.js";
import { store } from "./state.js";

const GLOBAL_RULES = [
  { rule: "min_setback", label: "Minimum setback", unit: "m", min: 0, max: 20, step: 0.1, default: 1.5 },
  { rule: "max_coverage_ratio", label: "Max site coverage", unit: "ratio", min: 0.1, max: 1, step: 0.01, default: 0.6 },
];

const ZONE_RULES = [
  { rule: "min_area", label: "Min area", unit: "sqm", min: 1, max: 200, step: 0.5, default: 8 },
  { rule: "max_area", label: "Max area", unit: "sqm", min: 1, max: 500, step: 0.5, default: 30 },
  { rule: "min_width", label: "Min width", unit: "m", min: 0.5, max: 30, step: 0.1, default: 2.4 },
  { rule: "min_height", label: "Min depth", unit: "m", min: 0.5, max: 30, step: 0.1, default: 2.4 },
  { rule: "max_width", label: "Max width", unit: "m", min: 0.5, max: 60, step: 0.1, default: 8 },
  { rule: "max_height", label: "Max depth", unit: "m", min: 0.5, max: 60, step: 0.1, default: 8 },
  { rule: "aspect_ratio_range", label: "Aspect ratio range", unit: "w:h", min: 0.2, max: 5, step: 0.1, default: [1, 1.5] },
];

function ruleSpec(list, rule) {
  return list.find((r) => r.rule === rule);
}

export class ControlPanel {
  constructor(container) {
    this.container = container;
    store.subscribe((s) => this.render(s));
  }

  render(s) {
    const project = s.project;
    this.container.innerHTML = "";
    const header = el("div", "panel-header", `<span>Control Plane</span>`);
    this.container.appendChild(header);

    if (!project) {
      const empty = el("div", "empty-hint", "Create a project to see its controls.");
      this.container.appendChild(empty);
      return;
    }

    const scroll = el("div", "control-scroll");
    scroll.appendChild(this._renderProjectMeta(project));
    scroll.appendChild(this._renderGlobalSection(project, s.summary, s.violations));
    scroll.appendChild(this._renderZonesSection(project, s));
    this.container.appendChild(scroll);
  }

  // -- Project meta -------------------------------------------------------
  _renderProjectMeta(project) {
    const wrap = el("div", "section");
    wrap.innerHTML = `<label class="field-label">Project name</label>`;
    const input = document.createElement("input");
    input.type = "text";
    input.className = "text-input";
    input.value = project.name;
    input.addEventListener("change", async () => {
      const result = await api.updateProjectMeta(project.id, { name: input.value || "Untitled Project" });
      store.applyProjectResult(result);
    });
    wrap.appendChild(input);
    if (project.structure_type) {
      wrap.appendChild(el("div", "structure-badge", `Template: ${project.structure_type}`));
    }
    return wrap;
  }

  // -- Global section -------------------------------------------------------
  _renderGlobalSection(project, summary, violations) {
    const section = el("div", "section");
    section.appendChild(el("div", "section-title", "Global"));

    // Aggregation: coverage bar
    if (summary) {
      const pct = Math.min(100, Math.round(summary.coverage_ratio * 100));
      const bar = el("div", "coverage-bar-wrap");
      bar.innerHTML = `
        <div class="coverage-bar"><div class="coverage-bar-fill" style="width:${pct}%"></div></div>
        <div class="coverage-text">${summary.built_area_sqm} / ${summary.site_area_sqm} sqm built (${pct}%), ${summary.zone_count} zones</div>
      `;
      section.appendChild(bar);
    }

    // Site dimensions
    section.appendChild(this._sliderRow({
      label: "Site width", value: project.site.width, min: 3, max: 500, step: 0.5, unit: "m",
      onCommit: async (v) => store.applyProjectResult(await api.updateSite(project.id, { width: v })),
    }));
    section.appendChild(this._sliderRow({
      label: "Site depth", value: project.site.height, min: 3, max: 500, step: 0.5, unit: "m",
      onCommit: async (v) => store.applyProjectResult(await api.updateSite(project.id, { height: v })),
    }));

    // Global violations
    const globalViolations = violations.filter((v) => !v.zone_id);
    if (globalViolations.length) {
      const box = el("div", "violations-box");
      for (const v of globalViolations) box.appendChild(el("div", `violation violation-${v.severity}`, v.message));
      section.appendChild(box);
    }

    // Global constraints list + add
    section.appendChild(el("div", "field-label", "Global constraints"));
    for (const c of project.constraints_global) {
      section.appendChild(this._constraintRow(c, GLOBAL_RULES, {
        onChange: async (value) => store.applyProjectResult(
          await api.upsertGlobalConstraint(project.id, { rule: c.rule, value, unit: c.unit })),
        onDelete: async () => store.applyProjectResult(await api.deleteGlobalConstraint(project.id, c.id)),
      }));
    }
    section.appendChild(this._addConstraintControl(GLOBAL_RULES, project.constraints_global, async (rule, spec) => {
      store.applyProjectResult(await api.upsertGlobalConstraint(project.id, { rule, value: spec.default, unit: spec.unit === "m" ? "m" : undefined }));
    }));

    return section;
  }

  // -- Zones section (grouped, drill-down) --------------------------------
  _renderZonesSection(project, s) {
    const section = el("div", "section");
    const titleRow = el("div", "section-title-row");
    titleRow.appendChild(el("div", "section-title", "Zones"));
    section.appendChild(titleRow);

    const groups = new Map();
    for (const zone of project.zones) {
      if (!groups.has(zone.type)) groups.set(zone.type, []);
      groups.get(zone.type).push(zone);
    }

    if (groups.size === 0) {
      section.appendChild(el("div", "empty-hint", "No zones yet — try the chat, or add one below."));
    }

    for (const [type, zones] of groups) {
      section.appendChild(this._renderGroup(project, type, zones, s));
    }

    section.appendChild(this._addZoneControl(project));
    return section;
  }

  _renderGroup(project, type, zones, s) {
    const expanded = s.expandedGroups.has(type);
    const totalArea = zones.reduce((sum, z) => sum + z.shape.width * z.shape.height, 0);
    const group = el("div", "zone-group");
    const head = el("div", "zone-group-header");
    head.innerHTML = `
      <span class="chevron ${expanded ? "open" : ""}">&#9656;</span>
      <span class="zone-group-label">${label(zones[0])} <span class="muted">(${zones.length})</span></span>
      <span class="zone-group-total">${totalArea.toFixed(1)} sqm</span>
    `;
    head.addEventListener("click", () => store.toggleGroup(type));
    group.appendChild(head);

    if (expanded) {
      const body = el("div", "zone-group-body");
      for (const zone of zones) body.appendChild(this._renderZoneCard(project, zone, s));
      group.appendChild(body);
    }
    return group;
  }

  _renderZoneCard(project, zone, s) {
    const expanded = s.expandedZones.has(zone.id) || s.selectedZoneId === zone.id;
    const card = el("div", "zone-card" + (s.selectedZoneId === zone.id ? " selected" : ""));
    const head = el("div", "zone-card-header");
    head.innerHTML = `
      <span class="chevron ${expanded ? "open" : ""}">&#9656;</span>
      <span class="zone-card-name">${zone.name}</span>
      <span class="muted">${(zone.shape.width * zone.shape.height).toFixed(1)} sqm</span>
    `;
    head.addEventListener("click", () => {
      store.toggleZoneCard(zone.id);
      store.selectZone(zone.id);
    });
    card.appendChild(head);

    if (expanded) {
      const body = el("div", "zone-card-body");

      const nameInput = document.createElement("input");
      nameInput.className = "text-input";
      nameInput.value = zone.name;
      nameInput.addEventListener("change", async () =>
        store.applyProjectResult(await api.updateZone(project.id, zone.id, { name: nameInput.value })));
      body.appendChild(labeled("Name", nameInput));

      body.appendChild(this._sliderRow({
        label: "Width", value: zone.shape.width, min: 0.5, max: Math.max(30, project.site.width), step: 0.1, unit: "m",
        onCommit: async (v) => store.applyProjectResult(await api.updateZone(project.id, zone.id, { width: v })),
      }));
      body.appendChild(this._sliderRow({
        label: "Depth", value: zone.shape.height, min: 0.5, max: Math.max(30, project.site.height), step: 0.1, unit: "m",
        onCommit: async (v) => store.applyProjectResult(await api.updateZone(project.id, zone.id, { height: v })),
      }));
      body.appendChild(this._sliderRow({
        label: "Position X", value: zone.shape.x, min: 0, max: Math.max(1, project.site.width), step: 0.1, unit: "m",
        onCommit: async (v) => store.applyProjectResult(await api.updateZone(project.id, zone.id, { x: v })),
      }));
      body.appendChild(this._sliderRow({
        label: "Position Y", value: zone.shape.y, min: 0, max: Math.max(1, project.site.height), step: 0.1, unit: "m",
        onCommit: async (v) => store.applyProjectResult(await api.updateZone(project.id, zone.id, { y: v })),
      }));

      const lockRow = el("div", "lock-row");
      const lockCb = document.createElement("input");
      lockCb.type = "checkbox";
      lockCb.checked = zone.locked;
      lockCb.addEventListener("change", async () =>
        store.applyProjectResult(await api.updateZone(project.id, zone.id, { locked: lockCb.checked })));
      lockRow.appendChild(lockCb);
      lockRow.appendChild(el("span", "field-label-inline", "Lock (exclude from auto-fix / drag)"));
      body.appendChild(lockRow);

      const zoneViolations = (s.violations || []).filter((v) => v.zone_id === zone.id);
      if (zoneViolations.length) {
        const box = el("div", "violations-box");
        for (const v of zoneViolations) box.appendChild(el("div", `violation violation-${v.severity}`, v.message));
        body.appendChild(box);
      }

      body.appendChild(el("div", "field-label", "Constraints"));
      for (const c of zone.constraints) {
        body.appendChild(this._constraintRow(c, ZONE_RULES, {
          onChange: async (value) => store.applyProjectResult(
            await api.upsertZoneConstraint(project.id, zone.id, { rule: c.rule, value, unit: c.unit })),
          onDelete: async () => store.applyProjectResult(await api.deleteZoneConstraint(project.id, zone.id, c.id)),
        }));
      }
      body.appendChild(this._addConstraintControl(ZONE_RULES, zone.constraints, async (rule, spec) => {
        store.applyProjectResult(await api.upsertZoneConstraint(project.id, zone.id, { rule, value: spec.default, unit: spec.unit === "sqm" ? "sqm" : spec.unit === "m" ? "m" : undefined }));
      }));

      const delBtn = el("button", "danger-btn", "Delete zone");
      delBtn.addEventListener("click", async () => store.applyProjectResult(await api.deleteZone(project.id, zone.id)));
      body.appendChild(delBtn);

      card.appendChild(body);
    }
    return card;
  }

  _addZoneControl(project) {
    const kb = store.get().kb;
    const wrap = el("div", "add-row");
    const select = document.createElement("select");
    select.className = "select-input";
    if (kb) {
      for (const [key, spec] of Object.entries(kb.zone_types)) {
        const opt = document.createElement("option");
        opt.value = key;
        opt.textContent = spec.label;
        select.appendChild(opt);
      }
    }
    const btn = el("button", "add-btn", "+ Add zone");
    btn.addEventListener("click", async () => {
      const result = await api.addZone(project.id, { zone_type: select.value });
      store.applyProjectResult(result);
    });
    wrap.appendChild(select);
    wrap.appendChild(btn);
    return wrap;
  }

  // -- Reusable sub-widgets -------------------------------------------------
  _sliderRow({ label: labelText, value, min, max, step, unit, onCommit }) {
    const row = el("div", "slider-row");
    row.appendChild(el("label", "field-label", `${labelText}`));
    const controls = el("div", "slider-controls");
    const range = document.createElement("input");
    range.type = "range";
    range.min = min; range.max = max; range.step = step; range.value = value;
    const numberOut = document.createElement("input");
    numberOut.type = "number";
    numberOut.min = min; numberOut.max = max; numberOut.step = step; numberOut.value = value;
    numberOut.className = "number-out";

    range.addEventListener("input", () => { numberOut.value = range.value; });
    range.addEventListener("change", () => onCommit(parseFloat(range.value)));
    numberOut.addEventListener("change", () => {
      range.value = numberOut.value;
      onCommit(parseFloat(numberOut.value));
    });

    controls.appendChild(range);
    controls.appendChild(numberOut);
    controls.appendChild(el("span", "unit-tag", unit));
    row.appendChild(controls);
    return row;
  }

  _constraintRow(constraint, ruleList, { onChange, onDelete }) {
    const spec = ruleSpec(ruleList, constraint.rule) || { label: constraint.rule, unit: constraint.unit || "" };
    const row = el("div", "constraint-row");
    row.appendChild(el("span", "constraint-label", spec.label));

    if (Array.isArray(constraint.value)) {
      const lo = document.createElement("input");
      lo.type = "number"; lo.className = "number-out small"; lo.value = constraint.value[0]; lo.step = 0.1;
      const hi = document.createElement("input");
      hi.type = "number"; hi.className = "number-out small"; hi.value = constraint.value[1]; hi.step = 0.1;
      const commit = () => onChange([parseFloat(lo.value), parseFloat(hi.value)]);
      lo.addEventListener("change", commit);
      hi.addEventListener("change", commit);
      row.appendChild(lo);
      row.appendChild(el("span", "muted", "to"));
      row.appendChild(hi);
    } else {
      const input = document.createElement("input");
      input.type = "number";
      input.className = "number-out small";
      input.value = constraint.value;
      input.step = spec.step || 0.5;
      input.addEventListener("change", () => onChange(parseFloat(input.value)));
      row.appendChild(input);
      row.appendChild(el("span", "unit-tag", constraint.unit || spec.unit || ""));
    }

    if (constraint.source === "default") row.appendChild(el("span", "default-tag", "default"));
    const del = el("button", "icon-btn", "×");
    del.title = "Remove constraint";
    del.addEventListener("click", onDelete);
    row.appendChild(del);
    return row;
  }

  _addConstraintControl(ruleList, existing, onAdd) {
    const existingRules = new Set(existing.map((c) => c.rule));
    const available = ruleList.filter((r) => !existingRules.has(r.rule));
    if (available.length === 0) return el("div", "muted small-note", "All constraint types set.");
    const wrap = el("div", "add-row");
    const select = document.createElement("select");
    select.className = "select-input";
    for (const r of available) {
      const opt = document.createElement("option");
      opt.value = r.rule;
      opt.textContent = r.label;
      select.appendChild(opt);
    }
    const btn = el("button", "add-btn", "+ Add constraint");
    btn.addEventListener("click", () => {
      const spec = ruleSpec(ruleList, select.value);
      onAdd(select.value, spec);
    });
    wrap.appendChild(select);
    wrap.appendChild(btn);
    return wrap;
  }
}

function label(zone) {
  return zone.type
    .split("_")
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(" ");
}

function el(tag, className, html) {
  const e = document.createElement(tag);
  if (className) e.className = className;
  if (html !== undefined) e.innerHTML = html;
  return e;
}

function labeled(labelText, inputEl) {
  const wrap = el("div", "field-row");
  wrap.appendChild(el("label", "field-label", labelText));
  wrap.appendChild(inputEl);
  return wrap;
}
