.pragma library

// Named shortcuts offered in each button's dropdown. `label` is a key into
// i18n/en.json, not display text. `action` is the exact config value that
// `omarchy-daydream config set` receives for that preset.

var KEY_COMBO = "key_combo"
var COMMAND = "command"

var PRESETS = [
  { id: "left_click", label: "preset.leftClick", action: { type: "mouse", button: "left" } },
  { id: "right_click", label: "preset.rightClick", action: { type: "mouse", button: "right" } },
  { id: "middle_click", label: "preset.middleClick", action: { type: "mouse", button: "middle" } },
  { id: "playpause", label: "preset.playPause", action: { type: "key", keys: "playpause" } },
  { id: "next", label: "preset.next", action: { type: "key", keys: "next" } },
  { id: "previous", label: "preset.previous", action: { type: "key", keys: "previous" } },
  { id: "volume_up", label: "preset.volumeUp", action: { type: "key", keys: "volumeup" } },
  { id: "volume_down", label: "preset.volumeDown", action: { type: "key", keys: "volumedown" } },
  { id: "mute", label: "preset.mute", action: { type: "key", keys: "mute" } },
  { id: "browser_back", label: "preset.browserBack", action: { type: "key", keys: "alt+left" } },
  { id: "browser_forward", label: "preset.browserForward", action: { type: "key", keys: "alt+right" } },
  { id: "fullscreen", label: "preset.fullscreen", action: { type: "key", keys: "f" } },
  { id: "window_fullscreen", label: "preset.windowFullscreen", action: { type: "key", keys: "super+f" } },
  { id: "escape", label: "preset.escape", action: { type: "key", keys: "esc" } },
  { id: "space", label: "preset.space", action: { type: "key", keys: "space" } },
  { id: "close_tab", label: "preset.closeTab", action: { type: "key", keys: "ctrl+w" } },
  { id: "omarchy_menu", label: "preset.omarchyMenu", action: { type: "command", command: "omarchy menu" } },
  { id: "air_toggle", label: "preset.airToggle", action: { type: "air-toggle" } },
  { id: "air_recenter", label: "preset.airRecenter", action: { type: "air-recenter" } },
  { id: "none", label: "preset.none", action: { type: "none" } }
]

// "Same as normal": only valid under `air_buttons`, so only rows that write
// there offer it (MappingRow.allowInherit).
var INHERIT = { id: "inherit", label: "preset.sameAsNormal", action: { type: "inherit" } }

// Action types that carry no parameters: equal whenever the type is.
var BARE_TYPES = ["none", "air-toggle", "air-recenter", "inherit"]

function sameAction(a, b) {
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return false
  if (a.type !== b.type) return false
  if (a.type === "mouse") return a.button === b.button
  if (a.type === "key") return a.keys === b.keys
  if (a.type === "command") return a.command === b.command
  return BARE_TYPES.indexOf(a.type) >= 0
}

// The preset id whose action equals `action`; KEY_COMBO or COMMAND for a
// custom key combo or command; "none" for anything missing or unrecognised.
function presetFor(action) {
  if (!action || typeof action !== "object") return "none"
  for (var i = 0; i < PRESETS.length; i++) {
    if (sameAction(PRESETS[i].action, action)) return PRESETS[i].id
  }
  if (sameAction(INHERIT.action, action)) return INHERIT.id
  if (action.type === "key") return KEY_COMBO
  if (action.type === "command") return COMMAND
  return "none"
}

function presetById(id) {
  for (var i = 0; i < PRESETS.length; i++) {
    if (PRESETS[i].id === id) return PRESETS[i]
  }
  if (id === INHERIT.id) return INHERIT
  return null
}

// The text a custom key/command field shows for `action`.
function customText(action, sentinel) {
  if (!action || typeof action !== "object") return ""
  if (sentinel === KEY_COMBO && action.type === "key") return String(action.keys || "")
  if (sentinel === COMMAND && action.type === "command") return String(action.command || "")
  return ""
}

// The config value a custom field commits.
function customAction(sentinel, text) {
  if (sentinel === COMMAND) return { type: "command", command: text }
  return { type: "key", keys: text.trim() }
}

var DEFAULT_BUTTONS = {
  click: { press: { type: "mouse", button: "left" } },
  app: { tap: { type: "mouse", button: "right" }, hold: { type: "key", keys: "f" },
         long: { type: "air-toggle" } },
  home: { tap: { type: "key", keys: "playpause" }, hold: { type: "key", keys: "alt+left" },
          long: { type: "none" } },
  vol_up: { tap: { type: "key", keys: "volumeup" }, repeat: true },
  vol_down: { tap: { type: "key", keys: "volumedown" }, repeat: true }
}

var DEFAULT_POINTER = { speed: 1.0, accel: 0.5 }
var DEFAULT_SCROLL = { speed: 1.0, edge: 0.2, natural: false }
var DEFAULT_HOLD_MS = 450
var DEFAULT_LONG_MS = 1500
var DEFAULT_AIR = { range: 25, smoothing: 0.5, idle_off_s: 60 }
var DEFAULT_AIR_BUTTONS = {
  click: { press: { type: "inherit" } },
  app: { tap: { type: "inherit" }, hold: { type: "inherit" }, long: { type: "inherit" } },
  home: { tap: { type: "air-recenter" }, hold: { type: "inherit" }, long: { type: "inherit" } },
  vol_up: { tap: { type: "inherit" } },
  vol_down: { tap: { type: "inherit" } }
}
