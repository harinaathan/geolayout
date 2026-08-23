// Minimal pub-sub store. No framework — the app is small enough that a
// single source of truth plus a re-render-on-change loop is easier to
// reason about than wiring up per-component state.

function createStore() {
  const state = {
    kb: null, // knowledge base: zone_types, structure_templates, constraint_rules
    llmConfigured: false,
    project: null, // full project payload from backend {id, name, site, zones, constraints_global, chat_history}
    violations: [],
    summary: null,
    selectedZoneId: null,
    expandedGroups: new Set(), // zone-type groups expanded in the control panel
    expandedZones: new Set(), // individual zone cards drilled into
    chatBusy: false,
    lastError: null,
  };

  const listeners = new Set();

  return {
    get: () => state,
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    set(patch) {
      Object.assign(state, patch);
      listeners.forEach((fn) => fn(state));
    },
    applyProjectResult(result) {
      // Shape returned by every project-mutating endpoint: {project, violations, summary, ...}
      this.set({
        project: result.project,
        violations: result.violations || [],
        summary: result.summary || null,
        lastError: null,
      });
    },
    selectZone(zoneId) {
      const expandedZones = new Set(state.expandedZones);
      const expandedGroups = new Set(state.expandedGroups);
      if (zoneId) {
        expandedZones.add(zoneId);
        const zone = state.project?.zones.find((z) => z.id === zoneId);
        if (zone) expandedGroups.add(zone.type);
      }
      this.set({ selectedZoneId: zoneId, expandedZones, expandedGroups });
    },
    toggleGroup(type) {
      const s = new Set(state.expandedGroups);
      s.has(type) ? s.delete(type) : s.add(type);
      this.set({ expandedGroups: s });
    },
    toggleZoneCard(zoneId) {
      const s = new Set(state.expandedZones);
      s.has(zoneId) ? s.delete(zoneId) : s.add(zoneId);
      this.set({ expandedZones: s });
    },
  };
}

export const store = createStore();
