"""Browser-persisted layout controls for the Streamlit dashboard."""

from __future__ import annotations

import copy
import json
from typing import Any

import streamlit as st


LAYOUT_COMPONENT_KEY = "resource_layout_controls"
LAYOUT_DEFAULTS: dict[str, Any] = {
    "sidebar_width": 304,
    "sidebar_mode": "expanded",
    "sidebar_position": "left",
    "density": "comfortable",
    "theme_mode": "dark",
    "theme_choice": "Emerald Night (Dark)",
    "order": [
        "chefguard",
        "optiroute",
        "nexus",
        "veritrace",
        "copilot",
        "ai_studio",
        "settings",
    ],
    "pinned": ["chefguard", "optiroute"],
    "hidden": [],
}

_HTML = """
<div class="layout-controls">
  <div class="layout-actions">
    <button class="toggle-sidebar" type="button" aria-label="Collapse sidebar (Ctrl+B)" title="Collapse sidebar (Ctrl+B)">
      <span aria-hidden="true">☰</span><span class="action-label">Sidebar</span>
    </button>
    <button class="open-settings" type="button" aria-haspopup="dialog" aria-expanded="false">
      <span aria-hidden="true">⚙</span><span>Customize layout</span>
    </button>
  </div>
  <div class="settings-backdrop" hidden>
    <section class="settings-panel" role="dialog" aria-modal="true" aria-labelledby="layout-title" tabindex="-1">
      <header class="panel-header">
        <div>
          <p class="eyebrow">YOUR WORKSPACE</p>
          <h2 id="layout-title">Customize layout</h2>
        </div>
        <button class="close-settings icon-button" type="button" aria-label="Close layout settings">×</button>
      </header>
      <p class="panel-description">Make the workspace feel like yours. Changes save automatically on this device.</p>

      <fieldset>
        <legend>Sidebar position</legend>
        <div class="segmented position-options">
          <button type="button" data-position="left">← Left</button>
          <button type="button" data-position="right">Right →</button>
        </div>
      </fieldset>

      <fieldset>
        <legend>Sidebar visibility</legend>
        <div class="segmented mode-options">
          <button type="button" data-mode="expanded">Full</button>
          <button type="button" data-mode="collapsed">Icon rail</button>
          <button type="button" data-mode="hidden">Hidden</button>
        </div>
      </fieldset>

      <fieldset>
        <legend>Sidebar width <output class="width-value"></output></legend>
        <input class="width-input" type="range" min="200" max="450" step="1" aria-label="Sidebar width, 200 to 450 pixels">
        <div class="range-ends"><span>200 px</span><span>450 px</span></div>
      </fieldset>

      <fieldset>
        <legend>Interface density</legend>
        <div class="segmented density-options">
          <button type="button" data-density="compact">Compact</button>
          <button type="button" data-density="comfortable">Comfortable</button>
          <button type="button" data-density="spacious">Spacious</button>
        </div>
      </fieldset>

      <fieldset>
        <legend>Theme and contrast</legend>
        <div class="segmented theme-options">
          <button type="button" data-theme="light">Light</button>
          <button type="button" data-theme="dark">Dark</button>
          <button type="button" data-theme="high-contrast">High contrast</button>
        </div>
      </fieldset>

      <fieldset>
        <legend>Navigation order and visibility</legend>
        <p class="field-help">Pin important links, change their order, or hide links you do not use.</p>
        <ol class="navigation-list"></ol>
      </fieldset>

      <p class="storage-status" role="status" aria-live="polite"></p>
      <footer class="panel-footer">
        <button class="reset-layout" type="button">Reset to default</button>
        <span class="saved-indicator">Saved automatically</span>
      </footer>
    </section>
  </div>
  <button class="resize-handle" type="button" aria-label="Resize sidebar" title="Drag to resize sidebar"></button>
</div>
"""

_CSS = """
:host { display: block; height: 44px; overflow: visible; }
.layout-controls, .layout-controls * { box-sizing: border-box; }
.layout-actions {
  position: relative; z-index: 20; display: flex; justify-content: flex-end;
  align-items: center; gap: 8px; height: 44px; padding: 0 1.2rem;
  font: 500 13px/1.2 system-ui, -apple-system, "Segoe UI", sans-serif;
}
.layout-actions button, .settings-panel button {
  min-height: 36px; border: 1px solid color-mix(in srgb, var(--accent-color, #10b981) 30%, transparent);
  border-radius: 9px; background: var(--card-bg, #18212f);
  color: var(--text-color, #f8fafc); cursor: pointer;
  font: inherit; transition: background .16s ease, border-color .16s ease, transform .16s ease;
}
.layout-actions button { padding: 0 12px; }
.layout-actions button:hover, .settings-panel button:hover { border-color: var(--accent-color, #10b981); }
.layout-actions button:focus-visible, .settings-panel button:focus-visible,
.settings-panel input:focus-visible { outline: 3px solid var(--accent-color, #10b981); outline-offset: 2px; }
.action-label { margin-left: 7px; }
.settings-backdrop[hidden] { display: none; }
.settings-backdrop {
  position: fixed; inset: 0; z-index: 10000; display: flex; justify-content: flex-end;
  background: rgb(2 6 23 / 48%); color: var(--text-color, #f8fafc);
  font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
}
.settings-panel {
  width: min(440px, 100vw); height: 100%; overflow: auto; padding: 24px;
  border-left: 1px solid color-mix(in srgb, var(--accent-color, #10b981) 30%, transparent);
  background: var(--bg-color, #0b1120);
  box-shadow: -16px 0 48px rgb(0 0 0 / 24%);
}
.panel-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; }
.panel-header h2 { margin: 0; color: var(--text-color, #f8fafc); font-size: 23px; letter-spacing: -.03em; }
.eyebrow { margin: 0 0 5px; color: var(--accent-color, #10b981); font-size: 10px; font-weight: 750; letter-spacing: .14em; }
.icon-button { width: 38px; min-width: 38px; min-height: 38px !important; padding: 0; font-size: 23px !important; }
.panel-description { margin: 8px 0 20px; color: var(--text-color, #cbd5e1); opacity: .8; }
.settings-panel fieldset { min-width: 0; margin: 0; padding: 16px 0; border: 0; border-top: 1px solid color-mix(in srgb, var(--accent-color, #10b981) 25%, transparent); }
.settings-panel legend { padding: 0; font-weight: 700; }
.segmented { display: flex; gap: 7px; margin-top: 9px; }
.segmented button { flex: 1; padding: 8px 7px; }
.segmented button[aria-pressed="true"] {
  border-color: var(--accent-color, #10b981); background: color-mix(in srgb, var(--accent-color, #10b981) 18%, var(--card-bg, #18212f));
  box-shadow: inset 0 0 0 1px var(--accent-color, #10b981);
}
.width-input { display: block; width: 100%; margin-top: 12px; accent-color: var(--accent-color, #10b981); }
.range-ends { display: flex; justify-content: space-between; color: var(--text-color, #cbd5e1); opacity: .72; font-size: 12px; }
.field-help { margin: 5px 0 10px; color: var(--text-color, #cbd5e1); opacity: .75; font-size: 12px; }
.navigation-list { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.navigation-item { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; align-items: center; padding: 9px; border: 1px solid color-mix(in srgb, var(--accent-color, #10b981) 25%, transparent); border-radius: 10px; }
.navigation-item.is-hidden { opacity: .58; }
.navigation-title { display: flex; align-items: center; gap: 8px; min-width: 0; font-weight: 600; }
.navigation-icon { width: 24px; text-align: center; }
.navigation-tools { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 4px; }
.navigation-tools button { min-width: 34px; min-height: 32px; padding: 4px 7px; font-size: 12px; }
.navigation-tools .pin-button[aria-pressed="true"] { color: var(--accent-color, #10b981); }
.storage-status { min-height: 20px; margin: 6px 0; color: var(--accent-color, #b45309); font-size: 12px; }
.panel-footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding-top: 16px; border-top: 1px solid color-mix(in srgb, var(--accent-color, #10b981) 25%, transparent); }
.panel-footer .reset-layout { padding: 8px 12px; }
.saved-indicator { color: var(--text-color, #cbd5e1); opacity: .72; font-size: 12px; }
.resize-handle {
  position: fixed; top: 0; bottom: 0; z-index: 1001; width: 8px; min-height: 0;
  padding: 0; border: 0; background: transparent; cursor: ew-resize; touch-action: none;
}
.resize-handle:hover, .resize-handle:focus-visible { background: color-mix(in srgb, var(--st-primary-color, #10b981) 48%, transparent); }
:host([data-position="left"]) .resize-handle { left: var(--layout-current-sidebar-width, 304px); }
:host([data-position="right"]) .resize-handle { right: var(--layout-current-sidebar-width, 304px); }
:host([data-mode="collapsed"]) .resize-handle, :host([data-mode="hidden"]) .resize-handle { display: none; }
@media (max-width: 760px) {
  .layout-actions { padding: 0 .75rem; }
  .settings-backdrop { justify-content: stretch; }
  .settings-panel { width: 100%; border-left: 0; padding: 20px 18px; }
  .resize-handle { display: none !important; }
  .segmented { flex-wrap: wrap; }
  .segmented button { min-width: 30%; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { scroll-behavior: auto !important; transition-duration: .01ms !important; }
}
"""

_JS = r"""
const STORAGE_KEY = "resource-ai-layout-v1";
const MODES = ["expanded", "collapsed", "hidden"];
const POSITIONS = ["left", "right"];
const DENSITIES = ["compact", "comfortable", "spacious"];
const THEMES = ["light", "dark", "high-contrast"];
const THEME_PRESETS = {
  light: "Daylight Civic (Light)",
  dark: "Emerald Night (Dark)",
  "high-contrast": "High Contrast",
};
const currentCallbacks = new WeakMap();
const keyListeners = new WeakMap();

function normalizePreferences(value, items) {
  const ids = items.map((item) => item.id);
  const validIds = new Set(ids);
  const uniqueIds = (list) => [...new Set((Array.isArray(list) ? list : []).filter((id) => validIds.has(id)))];
  const order = uniqueIds(value?.order);
  ids.forEach((id) => { if (!order.includes(id)) order.push(id); });
  const themeMode = THEMES.includes(value?.theme_mode) ? value.theme_mode : "dark";
  const themeChoices = ["Emerald Night (Dark)", "Daylight Civic (Light)", "Cyber Indigo (Dark Ops)", "High Contrast"];
  return {
    sidebar_width: Math.max(200, Math.min(450, Number(value?.sidebar_width) || 304)),
    sidebar_mode: MODES.includes(value?.sidebar_mode) ? value.sidebar_mode : "expanded",
    sidebar_position: POSITIONS.includes(value?.sidebar_position) ? value.sidebar_position : "left",
    density: DENSITIES.includes(value?.density) ? value.density : "comfortable",
    theme_mode: themeMode,
    theme_choice: themeChoices.includes(value?.theme_choice) ? value.theme_choice : THEME_PRESETS[themeMode],
    order,
    pinned: uniqueIds(value?.pinned),
    hidden: uniqueIds(value?.hidden),
  };
}

function readStored() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return { value: raw ? JSON.parse(raw) : null, error: "" };
  } catch (error) {
    return { value: null, error: "Saved preferences could not be read. Defaults are being used." };
  }
}

function saveStored(value) {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
    return "";
  } catch (error) {
    return "Browser storage is unavailable; preferences last only for this session.";
  }
}

export default function (component) {
  const { data, parentElement, setStateValue } = component;
  const host = parentElement.host || parentElement;
  const items = Array.isArray(data?.items) ? data.items : [];
  const root = parentElement.querySelector(".layout-controls");
  if (!root) return;

  const toggleButton = root.querySelector(".toggle-sidebar");
  const settingsButton = root.querySelector(".open-settings");
  const backdrop = root.querySelector(".settings-backdrop");
  const panel = root.querySelector(".settings-panel");
  const closeButton = root.querySelector(".close-settings");
  const widthInput = root.querySelector(".width-input");
  const widthValue = root.querySelector(".width-value");
  const status = root.querySelector(".storage-status");
  const resizeHandle = root.querySelector(".resize-handle");
  const sidebar = document.querySelector('[data-testid="stSidebar"]');
  if (!sidebar) return;

  const saved = readStored();
  const defaults = normalizePreferences(data?.defaults, items);
  const pythonPrefs = normalizePreferences(data?.preferences, items);
  const priorData = host.__layoutLastData;
  // Restore browser state on first mount; thereafter Python updates take precedence.
  const incomingDataChanged = priorData && JSON.stringify(priorData) !== JSON.stringify(data?.preferences);
  let prefs = normalizePreferences(
    incomingDataChanged ? data.preferences : (saved.value || data?.preferences || defaults),
    items,
  );
  host.__layoutLastData = JSON.parse(JSON.stringify(prefs));
  host.dataset.position = prefs.sidebar_position;
  host.dataset.mode = prefs.sidebar_mode;
  status.textContent = saved.error || "";
  if (incomingDataChanged) {
    status.textContent = saveStored(prefs);
    setStateValue("preferences", prefs);
  }
  if (!incomingDataChanged && saved.value && JSON.stringify(prefs) !== JSON.stringify(pythonPrefs)) {
    setStateValue("preferences", prefs);
  }

  const persist = (nextValue) => {
    prefs = normalizePreferences(nextValue, items);
    host.dataset.position = prefs.sidebar_position;
    host.dataset.mode = prefs.sidebar_mode;
    const storageError = saveStored(prefs);
    status.textContent = storageError;
    host.__layoutLastData = JSON.parse(JSON.stringify(prefs));
    setStateValue("preferences", prefs);
    render();
  };

  const isOpen = () => backdrop.hidden === false;
  const openSettings = () => {
    backdrop.hidden = false;
    settingsButton.setAttribute("aria-expanded", "true");
    closeButton.focus();
  };
  const closeSettings = () => {
    backdrop.hidden = true;
    settingsButton.setAttribute("aria-expanded", "false");
    settingsButton.focus();
  };

  const renderItems = () => {
    const list = root.querySelector(".navigation-list");
    list.replaceChildren();
    const sorted = prefs.order.map((id) => items.find((item) => item.id === id)).filter(Boolean);
    sorted.forEach((item, index) => {
      const hidden = prefs.hidden.includes(item.id);
      const pinned = prefs.pinned.includes(item.id);
      const row = document.createElement("li");
      row.className = `navigation-item${hidden ? " is-hidden" : ""}`;
      const title = document.createElement("span");
      title.className = "navigation-title";
      const icon = document.createElement("span");
      icon.className = "navigation-icon";
      icon.setAttribute("aria-hidden", "true");
      icon.textContent = item.icon;
      const name = document.createElement("span");
      name.textContent = item.name;
      title.append(icon, name);

      const tools = document.createElement("span");
      tools.className = "navigation-tools";
      const makeButton = (label, text, action, pressed) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = label.startsWith("Pin ") || label.startsWith("Unpin ") ? "pin-button" : "";
        button.textContent = text;
        button.setAttribute("aria-label", label);
        if (pressed !== undefined) button.setAttribute("aria-pressed", String(pressed));
        button.addEventListener("click", action);
        return button;
      };
      tools.append(
        makeButton(`Move ${item.name} up`, "↑", () => moveItem(index, -1)),
        makeButton(`Move ${item.name} down`, "↓", () => moveItem(index, 1)),
        makeButton(`${pinned ? "Unpin" : "Pin"} ${item.name}`, pinned ? "Pinned" : "Pin", () => {
          const next = new Set(prefs.pinned);
          pinned ? next.delete(item.id) : next.add(item.id);
          const pinnedItems = prefs.order.filter((id) => next.has(id));
          const unpinnedItems = prefs.order.filter((id) => !next.has(id));
          persist({ ...prefs, pinned: [...next], order: [...pinnedItems, ...unpinnedItems] });
        }, pinned),
        makeButton(`${hidden ? "Show" : "Hide"} ${item.name}`, hidden ? "Show" : "Hide", () => {
          const next = new Set(prefs.hidden);
          hidden ? next.delete(item.id) : next.add(item.id);
          persist({ ...prefs, hidden: [...next] });
        }),
      );
      row.append(title, tools);
      list.append(row);
    });
  };

  const moveItem = (index, direction) => {
    const order = [...prefs.order];
    const other = index + direction;
    if (other < 0 || other >= order.length) return;
    const item = order[index];
    const neighbor = order[other];
    const pinned = new Set(prefs.pinned);
    if (pinned.has(item) !== pinned.has(neighbor)) return;
    [order[index], order[other]] = [order[other], order[index]];
    persist({ ...prefs, order });
  };

  const render = () => {
    const modeNames = { expanded: "Collapse sidebar", collapsed: "Hide sidebar", hidden: "Show sidebar" };
    const nextMode = { expanded: "collapsed", collapsed: "hidden", hidden: "expanded" };
    toggleButton.setAttribute("aria-label", `${modeNames[prefs.sidebar_mode]} (Ctrl+B)`);
    toggleButton.title = `${modeNames[prefs.sidebar_mode]} (Ctrl+B)`;
    toggleButton.querySelector(".action-label").textContent = modeNames[prefs.sidebar_mode];
    widthInput.value = String(prefs.sidebar_width);
    widthValue.value = `${prefs.sidebar_width} px`;
    root.querySelectorAll("[data-mode]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.mode === prefs.sidebar_mode));
    });
    root.querySelectorAll("[data-position]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.position === prefs.sidebar_position));
    });
    root.querySelectorAll("[data-density]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.density === prefs.density));
    });
    root.querySelectorAll("[data-theme]").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.theme === prefs.theme_mode));
    });
    const rail = prefs.sidebar_mode === "collapsed";
    sidebar.style.setProperty("--layout-current-sidebar-width", rail ? "76px" : `${prefs.sidebar_width}px`);
    sidebar.style.removeProperty("width");
    sidebar.style.removeProperty("min-width");
    sidebar.style.removeProperty("max-width");
    renderItems();
    resizeHandle.style.left = prefs.sidebar_position === "left"
      ? `${rail ? 76 : prefs.sidebar_width}px`
      : "auto";
    resizeHandle.style.right = prefs.sidebar_position === "right"
      ? `${rail ? 76 : prefs.sidebar_width}px`
      : "auto";
    toggleButton.dataset.nextMode = nextMode[prefs.sidebar_mode];
  };

  const update = (patch) => persist({ ...prefs, ...patch });

  toggleButton.onclick = () => update({ sidebar_mode: toggleButton.dataset.nextMode });
  settingsButton.onclick = openSettings;
  closeButton.onclick = closeSettings;
  backdrop.onclick = (event) => {
    if (event.target === backdrop) closeSettings();
  };
  widthInput.oninput = () => {
    const value = Number(widthInput.value);
    widthValue.value = `${value} px`;
    if (prefs.sidebar_mode !== "collapsed") {
      sidebar.style.setProperty("width", `${value}px`, "important");
      sidebar.style.setProperty("min-width", `${value}px`, "important");
      sidebar.style.setProperty("max-width", `${value}px`, "important");
      sidebar.style.setProperty("--layout-current-sidebar-width", `${value}px`);
    }
  };
  widthInput.onchange = () => update({ sidebar_width: Number(widthInput.value) });
  root.querySelectorAll("[data-position]").forEach((button) => {
    button.onclick = () => update({ sidebar_position: button.dataset.position });
  });
  root.querySelectorAll("[data-mode]").forEach((button) => {
    button.onclick = () => update({ sidebar_mode: button.dataset.mode });
  });
  root.querySelectorAll("[data-density]").forEach((button) => {
    button.onclick = () => update({ density: button.dataset.density });
  });
  root.querySelectorAll("[data-theme]").forEach((button) => {
    button.onclick = () => update({
      theme_mode: button.dataset.theme,
      theme_choice: THEME_PRESETS[button.dataset.theme],
    });
  });
  root.querySelector(".reset-layout").onclick = () => {
    const reset = normalizePreferences(defaults, items);
    saveStored(reset);
    update(reset);
  };

  let dragStart = null;
  resizeHandle.onpointerdown = (event) => {
    if (window.matchMedia("(max-width: 1024px)").matches || prefs.sidebar_mode !== "expanded") return;
    dragStart = { x: event.clientX, width: prefs.sidebar_width, pointerId: event.pointerId };
    resizeHandle.setPointerCapture(event.pointerId);
    event.preventDefault();
  };
  resizeHandle.onpointermove = (event) => {
    if (!dragStart || event.pointerId !== dragStart.pointerId) return;
    const delta = prefs.sidebar_position === "left"
      ? event.clientX - dragStart.x
      : dragStart.x - event.clientX;
    const width = Math.max(200, Math.min(450, dragStart.width + delta));
    sidebar.style.setProperty("width", `${width}px`, "important");
    sidebar.style.setProperty("min-width", `${width}px`, "important");
    sidebar.style.setProperty("max-width", `${width}px`, "important");
    sidebar.style.setProperty("--layout-current-sidebar-width", `${width}px`);
    resizeHandle.style[prefs.sidebar_position] = `${width}px`;
    widthInput.value = String(width);
    widthValue.value = `${width} px`;
  };
  resizeHandle.onpointerup = (event) => {
    if (!dragStart || event.pointerId !== dragStart.pointerId) return;
    const width = Number(widthInput.value);
    dragStart = null;
    if (resizeHandle.hasPointerCapture(event.pointerId)) resizeHandle.releasePointerCapture(event.pointerId);
    update({ sidebar_width: width });
  };
  resizeHandle.onpointercancel = () => { dragStart = null; render(); };

  const ownerDocument = parentElement.ownerDocument;
  if (!keyListeners.has(parentElement)) {
    const onKeyDown = (event) => {
      const callback = currentCallbacks.get(parentElement);
      if (!callback) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "b") {
        event.preventDefault();
        callback.toggle();
      } else if (event.key === "Escape") {
        if (callback.isOpen()) callback.close();
        else if (window.matchMedia("(max-width: 1024px)").matches && callback.mode() === "expanded") {
          callback.collapse();
        }
      } else if (event.key === "Tab" && callback.isOpen()) {
        callback.trapFocus(event);
      }
    };
    const onClick = (event) => {
      const callback = currentCallbacks.get(parentElement);
      if (callback && window.matchMedia("(max-width: 1024px)").matches && callback.mode() === "expanded") {
        if (!sidebar.contains(event.target) && !host.contains(event.target)) callback.collapse();
      }
    };
    ownerDocument.addEventListener("keydown", onKeyDown);
    ownerDocument.addEventListener("click", onClick, true);
    keyListeners.set(parentElement, () => {
      ownerDocument.removeEventListener("keydown", onKeyDown);
      ownerDocument.removeEventListener("click", onClick, true);
    });
  }
  currentCallbacks.set(parentElement, {
    toggle: () => update({ sidebar_mode: toggleButton.dataset.nextMode }),
    mode: () => prefs.sidebar_mode,
    isOpen,
    close: closeSettings,
    collapse: () => update({ sidebar_mode: "collapsed" }),
    trapFocus: (event) => {
      const focusable = [...panel.querySelectorAll('button:not([disabled]), input:not([disabled])')];
      if (!focusable.length) return;
      const activeElement = parentElement.getRootNode().activeElement;
      if (event.shiftKey && activeElement === focusable[0]) {
        event.preventDefault();
        focusable[focusable.length - 1].focus();
      } else if (!event.shiftKey && activeElement === focusable[focusable.length - 1]) {
        event.preventDefault();
        focusable[0].focus();
      }
    },
  });
  render();

  return () => {
    const cleanup = keyListeners.get(parentElement);
    if (cleanup) cleanup();
    currentCallbacks.delete(parentElement);
    keyListeners.delete(parentElement);
  };
}
"""

_COMPONENT = st.components.v2.component(
    "resource_ai_layout_controls",
    html=_HTML,
    css=_CSS,
    js=_JS,
)


def render_layout_controls(
    items: list[dict[str, str]],
    preferences: dict[str, Any],
):
    """Render the layout toolbar and return its browser-synchronized state."""
    state = copy.deepcopy(preferences or LAYOUT_DEFAULTS)
    return _COMPONENT(
        key=LAYOUT_COMPONENT_KEY,
        data={
            "items": items,
            "preferences": state,
            "defaults": copy.deepcopy(LAYOUT_DEFAULTS),
        },
        default={"preferences": state},
        on_preferences_change=lambda: None,
        width="stretch",
        height=44,
    )


def parse_preferences(value: Any) -> dict[str, Any]:
    """Validate component state before applying it to the Streamlit app."""
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, dict):
        return copy.deepcopy(LAYOUT_DEFAULTS)
    allowed = set(LAYOUT_DEFAULTS["order"])
    result = copy.deepcopy(LAYOUT_DEFAULTS)
    result.update(value)
    try:
        width = int(result["sidebar_width"])
    except (TypeError, ValueError):
        width = LAYOUT_DEFAULTS["sidebar_width"]
    result["sidebar_width"] = max(200, min(450, width))
    result["sidebar_mode"] = (
        result["sidebar_mode"]
        if isinstance(result["sidebar_mode"], str)
        and result["sidebar_mode"] in {"expanded", "collapsed", "hidden"}
        else "expanded"
    )
    result["sidebar_position"] = (
        result["sidebar_position"]
        if isinstance(result["sidebar_position"], str)
        and result["sidebar_position"] in {"left", "right"}
        else "left"
    )
    result["density"] = (
        result["density"]
        if isinstance(result["density"], str)
        and result["density"] in {"compact", "comfortable", "spacious"}
        else "comfortable"
    )
    result["theme_mode"] = (
        result["theme_mode"]
        if isinstance(result["theme_mode"], str)
        and result["theme_mode"] in {"light", "dark", "high-contrast"}
        else "dark"
    )
    theme_choices = {
        "Emerald Night (Dark)",
        "Daylight Civic (Light)",
        "Cyber Indigo (Dark Ops)",
        "High Contrast",
    }
    result["theme_choice"] = (
        result["theme_choice"]
        if "theme_choice" in value
        and isinstance(result["theme_choice"], str)
        and result["theme_choice"] in theme_choices
        else {
            "light": "Daylight Civic (Light)",
            "dark": "Emerald Night (Dark)",
            "high-contrast": "High Contrast",
        }[result["theme_mode"]]
    )
    for key in ("order", "pinned", "hidden"):
        values = result[key] if isinstance(result[key], list) else []
        result[key] = list(
            dict.fromkeys(
                item for item in values if isinstance(item, str) and item in allowed
            )
        )
    result["order"] += [item for item in LAYOUT_DEFAULTS["order"] if item not in result["order"]]
    return result
