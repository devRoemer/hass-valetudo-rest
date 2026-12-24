// Tile card features for the room select of valetudo_rest:
//   custom:valetudo-room-select  - dropdown with a checkbox per room (multi select)
//   custom:valetudo-room-clean   - button that cleans the checked rooms (valetudo_rest.clean_segments)
// The checked rooms are kept per browser (localStorage), keyed by the room select entity,
// so both features on the same entity (even on different cards) share one selection.
// Plain custom elements, no build step and no frontend internals.

const DOMAIN = "valetudo_rest";
const STORE_PREFIX = "valetudo_rest.rooms.";
const CHANGE_EVENT = "valetudo-rest-rooms-changed";
const MDI_MENU_DOWN = "M7,10L12,15L17,10H7Z";

const STRINGS = {
  en: {
    rooms: "Rooms",
    none: "No room selected",
    none_short: "No room",
    all_rooms: "All rooms",
    count: (n) => `${n} rooms`,
    all: "All",
    clear: "None",
    clean: "Start cleaning",
    room_select: "Valetudo room selection (multiple)",
    room_clean: "Valetudo clean selected rooms",
    failed: "Cleaning could not be started",
  },
  de: {
    rooms: "Räume",
    none: "Kein Raum ausgewählt",
    none_short: "Kein Raum",
    all_rooms: "Alle Räume",
    count: (n) => `${n} Räume`,
    all: "Alle",
    clear: "Keine",
    clean: "Reinigung starten",
    room_select: "Valetudo Raumauswahl (mehrere)",
    room_clean: "Valetudo ausgewählte Räume reinigen",
    failed: "Reinigung konnte nicht gestartet werden",
  },
};

function strings(hass) {
  const lang = (hass?.locale?.language || hass?.language || navigator.language || "en").split("-")[0];
  return STRINGS[lang] || STRINGS.en;
}

// room label -> room id, in map order
function rooms(stateObj) {
  const ids = stateObj?.attributes?.room_ids;
  return ids && typeof ids === "object" ? Object.entries(ids).map(([name, id]) => ({ name, id: String(id) })) : [];
}

function loadSelection(entityId, stateObj) {
  let ids = [];
  try {
    ids = JSON.parse(localStorage.getItem(STORE_PREFIX + entityId)) || [];
  } catch (_err) {
    ids = [];
  }
  const known = new Set(rooms(stateObj).map((r) => r.id));
  // rooms that left the map drop out
  return Array.isArray(ids) ? ids.map(String).filter((id) => known.has(id)) : [];
}

function saveSelection(entityId, ids) {
  try {
    localStorage.setItem(STORE_PREFIX + entityId, JSON.stringify(ids));
  } catch (_err) {
    // storage full or blocked: the selection then lives until the next reload only
  }
  window.dispatchEvent(new CustomEvent(CHANGE_EVENT, { detail: { entityId } }));
}

function isRoomSelect(hass, entityId, stateObj) {
  if (!entityId || !entityId.startsWith("select.")) return false;
  const entry = hass?.entities?.[entityId];
  if (entry) return entry.platform === DOMAIN && entry.translation_key === "room";
  return !!stateObj?.attributes?.room_ids;
}

// HA passes supported(hass, context) since 2025; older versions passed supported(stateObj)
function supported(a, b) {
  if (b && typeof b === "object" && "entity_id" in b) {
    return isRoomSelect(a, b.entity_id, a?.states?.[b.entity_id]);
  }
  return isRoomSelect(null, a?.entity_id, a);
}

const BASE_STYLE = `
  :host {
    display: block;
    width: 100%;
    height: var(--feature-height, 42px);
    --vr-color: var(--feature-color, var(--state-icon-color, var(--primary-color)));
    --vr-radius: var(--feature-border-radius, 12px);
    font-family: var(--ha-font-family-body, inherit);
    -webkit-tap-highlight-color: transparent;
  }
  button.control {
    position: relative;
    display: flex;
    align-items: center;
    gap: 10px;
    box-sizing: border-box;
    width: 100%;
    height: 100%;
    margin: 0;
    padding: 6px 10px;
    border: none;
    border-radius: var(--vr-radius);
    background: none;
    color: var(--primary-text-color);
    font: inherit;
    font-size: var(--ha-font-size-m, 14px);
    letter-spacing: 0.25px;
    text-align: left;
    cursor: pointer;
    overflow: hidden;
    outline: none;
    user-select: none;
  }
  button.control::before {
    content: "";
    position: absolute;
    inset: 0;
    background-color: var(--vr-bg, var(--disabled-color));
    opacity: var(--vr-bg-opacity, 0.2);
    transition: background-color 180ms ease-in-out, opacity 180ms ease-in-out;
  }
  button.control:hover:not(:disabled) { --vr-bg: var(--ha-color-on-neutral-quiet, var(--disabled-color)); }
  button.control:focus-visible { box-shadow: 0 0 0 2px var(--vr-color); }
  button.control:disabled { cursor: not-allowed; color: var(--disabled-color); }
  button.control:disabled::before { opacity: 0.15; }
  button.control > * { position: relative; }
  ha-svg-icon { --mdc-icon-size: 20px; flex: none; }
`;

class ValetudoRoomSelectFeature extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._onChange = (ev) => {
      if (ev.detail?.entityId === this._entityId) this._render();
    };
    this._reposition = () => this._positionPopover();
  }

  static getStubConfig() {
    return { type: "custom:valetudo-room-select" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  set context(context) {
    this._context = context;
    this._render();
  }

  set stateObj(stateObj) {
    this._legacyStateObj = stateObj;
    this._render();
  }

  get _entityId() {
    return this._context?.entity_id || this._legacyStateObj?.entity_id;
  }

  get _stateObj() {
    return this._hass?.states?.[this._entityId] || this._legacyStateObj;
  }

  connectedCallback() {
    window.addEventListener(CHANGE_EVENT, this._onChange);
    this._render();
  }

  disconnectedCallback() {
    window.removeEventListener(CHANGE_EVENT, this._onChange);
    this._stopTracking();
  }

  _build() {
    this.shadowRoot.innerHTML = `
      <style>
        ${BASE_STYLE}
        .spacer { width: 0; flex: none; }
        .content { flex: 1; display: flex; flex-direction: column; justify-content: center; min-width: 0; }
        .content p { margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .label { font-size: var(--ha-font-size-s, 12px); letter-spacing: 0.4px; color: var(--secondary-text-color); }
        .label[hidden] { display: none; }
        .value { font-size: var(--ha-font-size-m, 14px); }
        [popover] {
          position: fixed;
          inset: auto;
          margin: 0;
          box-sizing: border-box;
          max-height: min(60vh, 420px);
          overflow: auto;
          padding: 4px 0;
          border: none;
          border-radius: var(--ha-border-radius-lg, 12px);
          background: var(--card-background-color, var(--ha-card-background, #fff));
          color: var(--primary-text-color);
          box-shadow: var(--ha-box-shadow-l, 0 4px 18px rgba(0, 0, 0, 0.25));
          font-family: var(--ha-font-family-body, inherit);
          font-size: var(--ha-font-size-m, 14px);
        }
        label.room {
          display: flex;
          align-items: center;
          gap: 12px;
          min-height: 40px;
          padding: 0 16px 0 12px;
          cursor: pointer;
          user-select: none;
        }
        label.room:hover { background: var(--secondary-background-color, rgba(127, 127, 127, 0.1)); }
        label.room input { width: 18px; height: 18px; margin: 0; accent-color: var(--vr-color); cursor: pointer; }
        .actions { display: flex; gap: 4px; padding: 4px 8px 2px; border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.2)); margin-top: 4px; }
        .actions button {
          flex: 1;
          border: none;
          border-radius: 8px;
          background: none;
          color: var(--primary-color);
          font: inherit;
          font-size: var(--ha-font-size-s, 12px);
          font-weight: var(--ha-font-weight-medium, 500);
          padding: 8px;
          cursor: pointer;
        }
        .actions button:hover { background: var(--secondary-background-color, rgba(127, 127, 127, 0.1)); }
      </style>
      <button class="control" part="control" aria-haspopup="listbox" aria-expanded="false">
        <div class="spacer"></div>
        <div class="content"><p class="label" hidden></p><p class="value"></p></div>
        <ha-svg-icon></ha-svg-icon>
      </button>
      <div popover="auto" role="listbox" aria-multiselectable="true"><div class="list"></div>
        <div class="actions"><button class="all"></button><button class="clear"></button></div>
      </div>
    `;
    const root = this.shadowRoot;
    this._button = root.querySelector("button.control");
    this._popover = root.querySelector("[popover]");
    this._list = root.querySelector(".list");
    root.querySelector("ha-svg-icon").path = MDI_MENU_DOWN;
    this._value = root.querySelector(".value");
    // refit the summary when the card changes width
    this._resize = new ResizeObserver(() => this._fitValue());
    this._resize.observe(this._button);
    this._button.addEventListener("click", () => this._toggle());
    this._popover.addEventListener("toggle", (ev) => {
      const open = ev.newState === "open";
      this._button.setAttribute("aria-expanded", String(open));
      if (open) this._startTracking();
      else this._stopTracking();
    });
    this._list.addEventListener("change", (ev) => {
      const box = ev.target;
      if (!(box instanceof HTMLInputElement)) return;
      const checked = new Set(loadSelection(this._entityId, this._stateObj));
      if (box.checked) checked.add(box.value);
      else checked.delete(box.value);
      // keep map order
      saveSelection(this._entityId, rooms(this._stateObj).map((r) => r.id).filter((id) => checked.has(id)));
    });
    root.querySelector(".all").addEventListener("click", () =>
      saveSelection(this._entityId, rooms(this._stateObj).map((r) => r.id)),
    );
    root.querySelector(".clear").addEventListener("click", () => saveSelection(this._entityId, []));
  }

  _render() {
    if (!this.isConnected || !this._entityId || !this._hass) return;
    if (!this._button) this._build();
    const t = strings(this._hass);
    const stateObj = this._stateObj;
    const all = rooms(stateObj);
    const selected = loadSelection(this._entityId, stateObj);
    const names = all.filter((r) => selected.includes(r.id)).map((r) => r.name);

    this._button.disabled = !stateObj || stateObj.state === "unavailable" || all.length === 0;
    const label = this.shadowRoot.querySelector(".label");
    label.textContent = this._config?.label ?? t.rooms;
    label.hidden = !this._config?.show_label;
    // longest first: every name, then fewer names +N, then the count; all rooms has its own short form
    const n = names.length;
    this._candidates = n === 0 ? [t.none, t.none_short] : [names.join(", ")];
    if (n > 1) {
      if (n === all.length) this._candidates.push(t.all_rooms);
      for (let k = n - 1; k >= 1; k--) this._candidates.push(`${names.slice(0, k).join(", ")} +${n - k}`);
      this._candidates.push(t.count(n));
    }
    this._fitValue();
    this._button.title = names.join(", ");
    this._button.setAttribute("aria-label", `${label.textContent}: ${names.join(", ") || t.none}`);
    this.shadowRoot.querySelector(".all").textContent = t.all;
    this.shadowRoot.querySelector(".clear").textContent = t.clear;

    const signature = JSON.stringify(all);
    if (signature !== this._roomsSignature) {
      this._roomsSignature = signature;
      this._list.replaceChildren(
        ...all.map((room) => {
          const label = document.createElement("label");
          label.className = "room";
          const box = document.createElement("input");
          box.type = "checkbox";
          box.value = room.id;
          const text = document.createElement("span");
          text.textContent = room.name;
          label.append(box, text);
          return label;
        }),
      );
    }
    for (const box of this._list.querySelectorAll("input")) box.checked = selected.includes(box.value);
    if (this._button.disabled && this._isOpen()) this._popover.hidePopover();
  }

  _fitValue() {
    const value = this._value;
    if (!value || !this._candidates) return;
    for (const text of this._candidates) {
      value.textContent = text;
      if (value.scrollWidth <= value.clientWidth) return;
    }
    // even the shortest form is cut: it keeps its ellipsis
  }

  _isOpen() {
    return this._popover?.matches(":popover-open");
  }

  _toggle() {
    if (this._isOpen()) {
      this._popover.hidePopover();
      return;
    }
    this._popover.showPopover();
    this._positionPopover();
  }

  _positionPopover() {
    if (!this._isOpen()) return;
    const rect = this._button.getBoundingClientRect();
    const pop = this._popover;
    pop.style.minWidth = `${rect.width}px`;
    const height = pop.offsetHeight;
    const below = window.innerHeight - rect.bottom;
    const top = below >= height + 8 || below >= rect.top ? rect.bottom + 4 : Math.max(8, rect.top - height - 4);
    const left = Math.min(rect.left, Math.max(8, window.innerWidth - pop.offsetWidth - 8));
    pop.style.top = `${top}px`;
    pop.style.left = `${left}px`;
  }

  _startTracking() {
    window.addEventListener("scroll", this._reposition, true);
    window.addEventListener("resize", this._reposition);
  }

  _stopTracking() {
    window.removeEventListener("scroll", this._reposition, true);
    window.removeEventListener("resize", this._reposition);
  }
}

class ValetudoRoomCleanFeature extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._onChange = (ev) => {
      if (ev.detail?.entityId === this._entityId) this._render();
    };
  }

  static getStubConfig() {
    return { type: "custom:valetudo-room-clean" };
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    const iterations = config.iterations ?? 1;
    if (!Number.isInteger(iterations) || iterations < 1) throw new Error("iterations must be a whole number >= 1");
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  set context(context) {
    this._context = context;
    this._render();
  }

  set stateObj(stateObj) {
    this._legacyStateObj = stateObj;
    this._render();
  }

  get _entityId() {
    return this._context?.entity_id || this._legacyStateObj?.entity_id;
  }

  get _stateObj() {
    return this._hass?.states?.[this._entityId] || this._legacyStateObj;
  }

  connectedCallback() {
    window.addEventListener(CHANGE_EVENT, this._onChange);
    this._render();
  }

  disconnectedCallback() {
    window.removeEventListener(CHANGE_EVENT, this._onChange);
  }

  _build() {
    this.shadowRoot.innerHTML = `
      <style>
        ${BASE_STYLE}
        button.control { justify-content: center; padding: 8px; }
        button.control:disabled { color: var(--disabled-text-color, var(--disabled-color)); }
        span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-weight: var(--ha-font-weight-medium, 500); }
      </style>
      <button class="control" part="control"><span></span></button>
    `;
    this._button = this.shadowRoot.querySelector("button");
    this._button.addEventListener("click", () => this._clean());
  }

  _render() {
    if (!this.isConnected || !this._entityId || !this._hass) return;
    if (!this._button) this._build();
    const t = strings(this._hass);
    const stateObj = this._stateObj;
    const selected = loadSelection(this._entityId, stateObj);
    this.shadowRoot.querySelector("span").textContent = this._config?.label ?? t.clean;
    this._button.disabled =
      this._busy || !stateObj || stateObj.state === "unavailable" || selected.length === 0;
  }

  async _clean() {
    const deviceId = this._hass?.entities?.[this._entityId]?.device_id;
    const segments = loadSelection(this._entityId, this._stateObj);
    if (!deviceId || segments.length === 0) return;
    this._busy = true;
    this._render();
    try {
      await this._hass.callService(DOMAIN, "clean_segments", {
        device_id: deviceId,
        segments,
        iterations: this._config?.iterations ?? 1,
      });
    } catch (err) {
      this.dispatchEvent(
        new CustomEvent("hass-notification", {
          detail: { message: `${strings(this._hass).failed}: ${err?.message || err}` },
          bubbles: true,
          composed: true,
        }),
      );
    } finally {
      this._busy = false;
      this._render();
    }
  }
}

if (!customElements.get("valetudo-room-select")) {
  customElements.define("valetudo-room-select", ValetudoRoomSelectFeature);
}
if (!customElements.get("valetudo-room-clean")) {
  customElements.define("valetudo-room-clean", ValetudoRoomCleanFeature);
}

window.customCardFeatures = window.customCardFeatures || [];
const t = strings(null);
for (const [type, name] of [
  ["valetudo-room-select", t.room_select],
  ["valetudo-room-clean", t.room_clean],
]) {
  if (!window.customCardFeatures.some((f) => f.type === type)) {
    window.customCardFeatures.push({ type, name, supported, configurable: false });
  }
}
