// Thin fetch wrapper around the GeoLayout backend REST API.
// Frontend is served by the same FastAPI process, so relative /api paths
// always hit the right origin — no base URL / CORS config needed.

const BASE = "/api";

async function req(method, path, body) {
  const res = await fetch(BASE + path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = j.detail || JSON.stringify(j);
    } catch (_) {
      /* ignore */
    }
    throw new Error(`${method} ${path} failed (${res.status}): ${detail}`);
  }
  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  health: () => req("GET", "/health"),
  knowledgeBase: () => req("GET", "/knowledge-base"),

  listProjects: () => req("GET", "/projects"),
  createProject: (body) => req("POST", "/projects", body),
  getProject: (id) => req("GET", `/projects/${id}`),
  deleteProject: (id) => req("DELETE", `/projects/${id}`),
  updateProjectMeta: (id, body) => req("PATCH", `/projects/${id}`, body),
  updateSite: (id, body) => req("PATCH", `/projects/${id}/site`, body),

  addZone: (id, body) => req("POST", `/projects/${id}/zones`, body),
  updateZone: (id, zoneId, body) => req("PATCH", `/projects/${id}/zones/${zoneId}`, body),
  deleteZone: (id, zoneId) => req("DELETE", `/projects/${id}/zones/${zoneId}`),

  upsertGlobalConstraint: (id, body) => req("POST", `/projects/${id}/constraints/global`, body),
  deleteGlobalConstraint: (id, cid) => req("DELETE", `/projects/${id}/constraints/global/${cid}`),
  upsertZoneConstraint: (id, zoneId, body) => req("POST", `/projects/${id}/constraints/zone/${zoneId}`, body),
  deleteZoneConstraint: (id, zoneId, cid) => req("DELETE", `/projects/${id}/constraints/zone/${zoneId}/${cid}`),

  chat: (id, message) => req("POST", `/projects/${id}/chat`, { message }),
};
