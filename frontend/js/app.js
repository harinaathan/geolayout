import { api } from "./api.js";
import { store } from "./state.js";
import { LayoutCanvas } from "./canvas.js";
import { ChatPanel } from "./chatPanel.js";
import { ControlPanel } from "./controlPanel.js";

const PROJECT_STORAGE_KEY = "geolayout.lastProjectId";

async function boot() {
  const canvas = new LayoutCanvas(document.getElementById("canvas-container"));
  const chat = new ChatPanel(document.getElementById("chat-panel"));
  new ControlPanel(document.getElementById("control-panel"));

  wireChrome(canvas);

  try {
    const health = await api.health();
    store.set({ llmConfigured: !!health.llm_configured });
    chat.setLlmConfigured(!!health.llm_configured);
  } catch (e) {
    setGlobalError("Cannot reach the backend. Is `uvicorn app.main:app` running? See README.md.");
    return;
  }

  const kb = await api.knowledgeBase();
  store.set({ kb });

  await loadOrCreateInitialProject();

  window.addEventListener("resize", () => canvas.render());
}

async function loadOrCreateInitialProject() {
  const savedId = localStorage.getItem(PROJECT_STORAGE_KEY);
  if (savedId) {
    try {
      const result = await api.getProject(savedId);
      store.applyProjectResult(result);
      return;
    } catch (_) {
      // saved project no longer exists — fall through to creating a new one
    }
  }
  const result = await api.createProject({ name: "Untitled Project", site_width: 20, site_height: 15 });
  localStorage.setItem(PROJECT_STORAGE_KEY, result.project.id);
  store.applyProjectResult(result);
}

function wireChrome(canvas) {
  document.getElementById("new-project-btn").addEventListener("click", async () => {
    if (!confirm("Start a new project? The current one stays saved and reachable by ID, but won't be your active project anymore.")) return;
    const result = await api.createProject({ name: "Untitled Project", site_width: 20, site_height: 15 });
    localStorage.setItem(PROJECT_STORAGE_KEY, result.project.id);
    store.applyProjectResult(result);
  });

  document.getElementById("collapse-panel-btn").addEventListener("click", () => {
    const dock = document.getElementById("right-dock");
    dock.classList.toggle("collapsed");
    const btn = document.getElementById("collapse-panel-btn");
    btn.textContent = dock.classList.contains("collapsed") ? "‹" : "›";
    canvas.render();
    setTimeout(() => canvas.render(), 200); // once the collapse transition settles
  });

  wireResizer();

  store.subscribe((s) => {
    const bar = document.getElementById("error-bar");
    if (s.lastError) {
      bar.textContent = s.lastError;
      bar.classList.add("visible");
    } else {
      bar.classList.remove("visible");
    }
  });
}

function setGlobalError(msg) {
  store.set({ lastError: msg });
}

// Drag handle between the chat and control cards, so the user can decide
// how much of the right dock goes to conversation vs. sliders.
function wireResizer() {
  const resizer = document.getElementById("dock-resizer");
  const chatPanel = document.getElementById("chat-panel");
  let dragging = false;

  resizer.addEventListener("mousedown", (e) => {
    dragging = true;
    e.preventDefault();
  });
  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const dock = document.getElementById("right-dock");
    const rect = dock.getBoundingClientRect();
    const ratio = Math.min(0.8, Math.max(0.15, (e.clientY - rect.top) / rect.height));
    chatPanel.style.flex = `${ratio} 1 0`;
  });
  window.addEventListener("mouseup", () => { dragging = false; });
}

boot();
