import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Bar icon for the Daydream controller daemon.
//
// Everything this widget knows comes from the `omarchy-daydream` CLI: it
// polls `status --json`, reads `config get --json`, and changes settings only
// through `config set` and the other subcommands. It never touches the
// config or status files itself. Panel.qml draws the menu and calls back into
// the functions here.
//
// Left click   - open the menu
// Middle click - turn the controller on or off (`enable` / `disable`)
//
// While the air mouse is on the icon swaps to a cursor glyph, at full
// brightness, with the tooltip "Air mouse" (plus the battery level when
// known). The glyph stays through a transient error: the daemon reports
// `air` only while the controller is connected and air mode is on.
BarWidget {
  id: root
  moduleName: "smokinggnu83.daydream"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // ---- What the daemon reports (status --json) -------------------------
  // "disabled" | "searching" | "connecting" | "connected" | "error" | "stopped"
  property string daemonState: "stopped"
  property var battery: null          // 0-100, or null when unknown
  property string address: ""         // "" when not paired
  property string daemonError: ""
  property string daemonVersion: ""
  property bool air: false            // status `air`: connected and air mouse on

  // ---- Environment ---------------------------------------------------------
  // True when the CLI is not on PATH or the systemd user unit is missing.
  property bool setupNeeded: false
  // Status polling waits for the first setup check, so a missing CLI is never
  // spawned (and logged as a failed start) every two seconds.
  property bool setupChecked: false

  // ---- Effective config (config get --json); null until first read --------
  property var config: null
  // Why `config get` failed (e.g. an invalid config file); "" otherwise.
  property string configError: ""
  // Last {"ok":false} from a non-config action (pair, forget, start, ...).
  property string actionError: ""

  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/+$/, "")
  property string manifestVersion: ""

  readonly property bool paired: address !== ""
  readonly property bool connected: !setupNeeded && daemonState === "connected"
  readonly property bool airActive: !setupNeeded && air
    && (daemonState === "connected" || daemonState === "error")
  readonly property bool versionMismatch: daemonVersion !== "" && manifestVersion !== ""
    && daemonState !== "stopped" && daemonVersion !== manifestVersion
  // Which panel layout to show: "setup" | "stopped" | "mismatch" | "full".
  readonly property string view: setupNeeded ? "setup"
    : daemonState === "stopped" ? "stopped"
    : versionMismatch ? "mismatch"
    : "full"
  readonly property bool enabledFlag: config && typeof config.enabled === "boolean"
    ? config.enabled : daemonState !== "disabled"

  readonly property string stateLabel: {
    if (setupNeeded) return strings.t("state.setup")
    switch (daemonState) {
    case "connected":
      return battery !== null
        ? strings.t("state.connectedBattery").arg(Commons.I18n.formatNumber(battery))
        : strings.t("state.connected")
    case "searching": return paired ? strings.t("state.searching") : strings.t("state.notPaired")
    case "connecting": return strings.t("state.connecting")
    case "disabled": return strings.t("state.disabled")
    case "error": return strings.t("state.error")
    default: return strings.t("state.stopped")
    }
  }

  // The remote glyph (nf-md-remote) outside air mode: a Bluetooth glyph while
  // searching was indistinguishable from Omarchy's own Bluetooth widget, so the
  // icon seemed to vanish. State shows through dimming (anything but connected)
  // and the tooltip. In air mode, nf-md-cursor_default_click (present in
  // JetBrainsMono Nerd Font, the `monospace` family the bar draws with).
  readonly property string glyph: airActive ? "\u{f0a5f}" : "\u{f0454}"
  readonly property bool dimmed: !connected && !airActive

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  FileView {
    id: manifestFile
    path: root.pluginDir + "/manifest.json"
    blockLoading: true
    printErrors: false
    onLoaded: root.manifestVersion = root.parseManifestVersion(text())
    onLoadFailed: root.manifestVersion = ""
  }

  function parseManifestVersion(text) {
    try {
      var m = JSON.parse(text)
      var v = m && typeof m.version === "string" ? m.version : ""
      return v.length <= 32 ? v : ""
    } catch (e) {
      return ""
    }
  }

  // ---- Parsing (never throws) ---------------------------------------------
  readonly property var knownStates: ["disabled", "searching", "connecting", "connected", "error", "stopped"]

  function clip(value, max) {
    return typeof value === "string" ? value.slice(0, max) : ""
  }

  function applyStatus(text) {
    var d = null
    try { d = JSON.parse(String(text || "")) } catch (e) { d = null }
    if (!d || typeof d !== "object" || root.knownStates.indexOf(d.state) < 0) {
      root.daemonState = "stopped"
      root.battery = null
      root.daemonError = ""
      root.daemonVersion = ""
      root.air = false
      return
    }
    root.daemonState = d.state
    root.battery = (typeof d.battery === "number" && isFinite(d.battery) && d.battery >= 0 && d.battery <= 100)
      ? Math.round(d.battery) : null
    root.address = clip(d.address, 64)
    root.daemonError = clip(d.error, 300)
    root.daemonVersion = clip(d.version, 32)
    root.air = d.air === true
  }

  function applyConfig(text) {
    try {
      var d = JSON.parse(String(text || ""))
      if (d && typeof d === "object" && d.ok !== false && d.buttons && typeof d.buttons === "object")
        root.config = d
    } catch (e) {
      // Keep the last good config.
    }
  }

  // {"ok": bool, "error": string}; anything unparseable is a failure.
  function parseResult(text, exitCode) {
    try {
      var d = JSON.parse(String(text || "").trim())
      if (d && typeof d === "object" && d.ok === true) return { ok: true, error: "" }
      if (d && typeof d === "object" && d.ok === false)
        return { ok: false, error: clip(String(d.error || ""), 300) || strings.t("error.commandFailed") }
    } catch (e) {
    }
    return exitCode === 0 ? { ok: true, error: "" } : { ok: false, error: strings.t("error.commandFailed") }
  }

  // ---- Polling --------------------------------------------------------------
  // A refresh asked for while the previous read is still running marks it
  // dirty: that read may predate the change, so its output is dropped and the
  // read runs again as soon as it ends.
  property bool statusDirty: false
  property bool configDirty: false

  function refreshStatus() {
    if (!root.setupChecked || root.setupNeeded) return
    if (statusProc.running) root.statusDirty = true
    else statusProc.running = true
  }

  function refreshConfig() {
    if (!root.setupChecked || root.setupNeeded) return
    if (configProc.running) root.configDirty = true
    else configProc.running = true
  }

  function rerunIfDirty() {
    if (root.statusDirty && !statusProc.running) { root.statusDirty = false; root.refreshStatus() }
    if (root.configDirty && !configProc.running) { root.configDirty = false; root.refreshConfig() }
  }

  function setSetupResult(needed) {
    var becameReady = !needed && (root.setupNeeded || !root.setupChecked)
    root.setupNeeded = needed
    root.setupChecked = true
    if (needed) {
      root.applyStatus("")
      root.config = null
    } else if (becameReady) {
      root.refreshStatus()
      root.refreshConfig()
    }
  }

  function checkSetup() {
    if (!whichProc.running && !unitProc.running) whichProc.running = true
  }

  function refreshAll() {
    checkSetup()
    refreshStatus()
    refreshConfig()
  }

  Process {
    id: statusProc
    command: ["omarchy-daydream", "status", "--json"]
    property bool exitSeen: false
    stdout: StdioCollector { id: statusOut; waitForEnd: true }
    onStarted: exitSeen = false
    onExited: function(exitCode) {
      exitSeen = true
      if (!root.statusDirty) root.applyStatus(exitCode === 0 ? statusOut.text : "")
    }
    // A command that cannot start never exits; count it as stopped.
    onRunningChanged: if (!running) Qt.callLater(function() {
      if (!statusProc.exitSeen && !root.statusDirty) root.applyStatus("")
      root.rerunIfDirty()
    })
  }

  Process {
    id: configProc
    command: ["omarchy-daydream", "config", "get", "--json"]
    stdout: StdioCollector { id: configOut; waitForEnd: true }
    onExited: function(exitCode) {
      if (root.configDirty) return
      if (exitCode === 0) {
        root.applyConfig(configOut.text)
        root.configError = ""
      } else {
        root.configError = root.parseResult(configOut.text, exitCode).error
      }
    }
    onRunningChanged: if (!running) Qt.callLater(root.rerunIfDirty)
  }

  Process {
    id: whichProc
    command: ["which", "omarchy-daydream"]
    property bool exitSeen: false
    onStarted: exitSeen = false
    onExited: function(exitCode) {
      exitSeen = true
      if (exitCode === 0) unitProc.running = true
      else root.setSetupResult(true)
    }
    onRunningChanged: if (!running) Qt.callLater(function() { if (!whichProc.exitSeen) root.setSetupResult(true) })
  }

  Process {
    id: unitProc
    command: ["systemctl", "--user", "cat", "omarchy-daydream"]
    property bool exitSeen: false
    onStarted: exitSeen = false
    onExited: function(exitCode) {
      exitSeen = true
      root.setSetupResult(exitCode !== 0)
    }
    onRunningChanged: if (!running) Qt.callLater(function() { if (!unitProc.exitSeen) root.setSetupResult(true) })
  }

  Timer {
    interval: 2000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      root.refreshStatus()
      // Settings can change outside the panel (CLI, hand edits); keep an
      // open panel current.
      if (root.opened) root.refreshConfig()
    }
  }

  Timer {
    id: airRefresh
    interval: 700
    repeat: false
    onTriggered: root.refreshStatus()
  }

  // The CLI or unit can appear (install) or vanish (uninstall) at any time.
  Timer {
    interval: 10000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: root.checkSetup()
  }

  // ---- Actions ----------------------------------------------------------------
  // One command at a time, in order. Each job is {argv, done}; `done` gets the
  // parsed {ok, error}. Every finished command is followed by a refresh.
  property var queue: []
  property var currentJob: null

  function run(argv, done) {
    root.queue.push({ argv: argv, done: done || null })
    pump()
  }

  function cli(args, done) {
    run(["omarchy-daydream"].concat(args), done)
  }

  function pump() {
    if (root.currentJob || actionProc.running || root.queue.length === 0) return
    root.currentJob = root.queue.shift()
    actionProc.command = root.currentJob.argv
    actionProc.running = true
  }

  function finishJob(result) {
    var job = root.currentJob
    root.currentJob = null
    if (job && job.done) {
      try { job.done(result) } catch (e) { console.warn("smokinggnu83.daydream: action callback failed: " + e) }
    }
    root.refreshStatus()
    root.refreshConfig()
    Qt.callLater(root.pump)
  }

  Process {
    id: actionProc
    command: []
    stdout: StdioCollector { id: actionOut; waitForEnd: true }
    onExited: function(exitCode) {
      if (root.currentJob) root.finishJob(root.parseResult(actionOut.text, exitCode))
    }
    onRunningChanged: if (!running) Qt.callLater(function() {
      if (root.currentJob && !actionProc.running)
        root.finishJob({ ok: false, error: strings.t("error.commandFailed") })
    })
  }

  // Report a failed non-config action in the panel; clear it on success.
  function reportAction(result) {
    root.actionError = result && !result.ok ? result.error : ""
  }

  function configSet(path, value, done) {
    cli(["config", "set", path, JSON.stringify(value)], done)
  }

  function setEnabled(on) {
    cli([on ? "enable" : "disable"], reportAction)
  }

  function toggleEnabled() {
    if (!root.setupNeeded) setEnabled(!root.enabledFlag)
  }

  // Air mouse runtime switch and recentre. `done` gets {ok, error}.
  // The CLI only queues the request; the daemon applies it on its 0.5 s
  // control poll, so the refresh right after the command usually reads the
  // old state. One more read shortly after lands the real one.
  function setAir(on, done) {
    cli(["air", on ? "on" : "off"], function(result) {
      airRefresh.restart()
      ;(done || reportAction)(result)
    })
  }
  function recenterAir(done) { cli(["air", "recenter"], done || reportAction) }

  function pair() { cli(["pair"], reportAction) }
  function forget() { cli(["forget"], reportAction) }
  function restartDaemon() { cli(["restart"], reportAction) }
  function startDaemon() { run(["systemctl", "--user", "start", "omarchy-daydream"], reportAction) }

  // Single-quote for a POSIX shell: ' becomes '\''.
  function shellQuote(s) {
    return "'" + String(s).replace(/'/g, "'\\''") + "'"
  }

  function finishSetup() {
    // Omarchy's presentation terminal keeps the window open on a Done/Failed
    // prompt, so the installer output can be read. It joins its args into a
    // `bash -c` string, hence one pre-quoted argument. Through bash, so a
    // checkout without exec bits still runs.
    Quickshell.execDetached(["omarchy-launch-floating-terminal-with-presentation",
                             "bash " + root.shellQuote(root.pluginDir + "/install.sh")])
  }

  // ---- Panel hosting (same shape as the built-in weather widget) -------------
  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    target.bar = root.bar
    target.settings = root.settings
    target.anchorItem = button
    target.host = root
  }

  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

  function open() { if (panelLoader.item) panelLoader.item.open() }
  function close() { if (panelLoader.item) panelLoader.item.close() }
  function toggle() { if (panelLoader.item) panelLoader.item.toggle() }
  function closeForPopoutSwitch() { if (panelLoader.item) panelLoader.item.closeForPopoutSwitch() }

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.glyph
    dimmed: root.dimmed
    // `active` paints the bar's urgent colour: the warning tint for errors.
    active: root.daemonState === "error" && !root.setupNeeded
    // The connected label already carries the battery level. An error
    // (even with air still on) keeps the error tooltip.
    tooltipText: root.airActive && root.daemonState === "connected"
      ? (root.battery !== null
        ? strings.t("tooltip.airBattery").arg(Commons.I18n.formatNumber(root.battery))
        : strings.t("tooltip.air"))
      : root.battery !== null && !root.setupNeeded && root.daemonState !== "connected"
      ? strings.t("tooltip.battery").arg(root.stateLabel).arg(Commons.I18n.formatNumber(root.battery))
      : root.stateLabel
    onPressed: function(b) {
      if (b === Qt.MiddleButton) root.toggleEnabled()
      else root.toggle()
    }
  }
}
