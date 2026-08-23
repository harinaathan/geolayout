import { api } from "./api.js";
import { store } from "./state.js";

export class ChatPanel {
  constructor(container) {
    this.container = container;
    this.container.innerHTML = `
      <div class="panel-header">
        <span>Chat</span>
        <span class="llm-badge" id="llm-badge">checking…</span>
      </div>
      <div class="chat-messages" id="chat-messages"></div>
      <form class="chat-input-row" id="chat-form">
        <input id="chat-input" type="text" autocomplete="off"
               placeholder="e.g. design a 3bhk house on a 15x20m site" />
        <button type="submit" id="chat-send">Send</button>
      </form>
    `;
    this.messagesEl = this.container.querySelector("#chat-messages");
    this.inputEl = this.container.querySelector("#chat-input");
    this.badgeEl = this.container.querySelector("#llm-badge");

    this.container.querySelector("#chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      this._send();
    });

    store.subscribe((s) => this._render(s));
  }

  setLlmConfigured(configured) {
    this.badgeEl.textContent = configured ? "LLM: connected" : "LLM: offline mode";
    this.badgeEl.classList.toggle("badge-ok", configured);
    this.badgeEl.classList.toggle("badge-warn", !configured);
  }

  async _send() {
    const message = this.inputEl.value.trim();
    const { project, chatBusy } = store.get();
    if (!message || !project || chatBusy) return;
    this.inputEl.value = "";
    store.set({ chatBusy: true });
    // optimistic local echo
    const optimisticHistory = [...project.chat_history, { role: "user", content: message }];
    store.set({ project: { ...project, chat_history: optimisticHistory } });
    try {
      const result = await api.chat(project.id, message);
      store.applyProjectResult(result);
    } catch (err) {
      store.set({ lastError: String(err.message || err) });
    } finally {
      store.set({ chatBusy: false });
    }
  }

  _render(s) {
    const history = s.project?.chat_history || [];
    this.messagesEl.innerHTML = "";
    if (history.length === 0) {
      const hint = document.createElement("div");
      hint.className = "chat-hint";
      hint.textContent = "Try: \"design a 2bhk house on a 12x18m site\", \"add a bedroom\", " +
        "\"set global setback to 2m\", \"set kitchen minimum area to 9 sqm\".";
      this.messagesEl.appendChild(hint);
    }
    for (const msg of history) {
      const bubble = document.createElement("div");
      bubble.className = `chat-bubble chat-${msg.role}`;
      bubble.textContent = msg.content;
      this.messagesEl.appendChild(bubble);
    }
    if (s.chatBusy) {
      const busy = document.createElement("div");
      busy.className = "chat-bubble chat-assistant chat-thinking";
      busy.textContent = "Thinking…";
      this.messagesEl.appendChild(busy);
    }
    this.messagesEl.scrollTop = this.messagesEl.scrollHeight;
  }
}
