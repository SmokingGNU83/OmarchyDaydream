import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "components"
import "Presets.js" as Presets

// The Daydream menu. Loaded by BarWidget.qml, which injects `host` (itself)
// and owns all state and every CLI call; this file only draws.
Panel {
  id: root
  moduleName: "smokinggnu83.daydream"
  manageIpc: false

  property var anchorItem: null
  property var host: null
  // The bar identifies panels by the widget in its slot, not this item.
  readonly property var barIdentity: host || root

  Commons.Translations { id: tr; directory: Qt.resolvedUrl("i18n") }

  readonly property color fg: root.bar ? root.bar.foreground : Commons.Color.foreground
  readonly property string fontFamily: root.bar ? root.bar.fontFamily : Style.font.family

  // ---- Host state, null-safe ----------------------------------------------
  readonly property string view: host ? host.view : "stopped"
  readonly property string daemonState: host ? host.daemonState : "stopped"
  readonly property string stateLabel: host ? host.stateLabel : ""
  readonly property string daemonError: host ? host.daemonError : ""
  readonly property string actionError: host ? host.actionError : ""
  readonly property bool paired: host ? host.paired : false
  readonly property var config: host ? host.config : null
  readonly property var buttons: config && config.buttons ? config.buttons : ({})
  readonly property var airButtons: config && config.air_buttons ? config.air_buttons : ({})
  // Air on/off and Recentre only mean something with a live controller.
  readonly property bool connected: host ? host.connected : false
  readonly property bool airActive: host ? host.airActive : false
  // Settings controls only render from a config actually read from the CLI.
  readonly property bool settingsReady: view === "full" && config !== null

  function cfg(section, key, fallback) {
    var s = root.config ? root.config[section] : null
    var v = s && typeof s === "object" ? s[key] : undefined
    return typeof v === typeof fallback ? v : fallback
  }

  function slot(button, name) {
    var b = root.buttons[button]
    return b && typeof b === "object" ? b[name] : null
  }

  function airSlot(button, name) {
    var b = root.airButtons[button]
    return b && typeof b === "object" ? b[name] : null
  }

  readonly property real slotWidth: Style.space(64)

  // ---- Live button state (the daemon's buttons.json) -----------------------
  // Raw physical state, written by the daemon on every button change and
  // all-false on disconnect. Anything missing or malformed means "nothing
  // pressed"; highlights show only while the controller is connected, so a
  // stale file can never leave one lit.
  readonly property var buttonNames: ["click", "app", "home", "vol_up", "vol_down"]
  readonly property string buttonsPath: {
    var dir = Quickshell.env("XDG_RUNTIME_DIR")
    return dir ? dir + "/omarchy-daydream/buttons.json" : ""
  }
  property var buttonState: ({})
  property bool buttonsMissing: true

  function applyButtons(text) {
    var d = null
    try { d = JSON.parse(String(text || "")) } catch (e) { d = null }
    var next = {}
    for (var i = 0; i < root.buttonNames.length; i++) {
      var name = root.buttonNames[i]
      next[name] = !!d && typeof d === "object" && d[name] === true
    }
    root.buttonState = next
  }

  function isDown(name) { return root.connected && root.buttonState[name] === true }

  readonly property string pressedText: {
    var keys = { click: "button.click", app: "button.app", home: "button.home",
                 vol_up: "button.volUp", vol_down: "button.volDown" }
    var names = []
    for (var i = 0; i < root.buttonNames.length; i++)
      if (root.isDown(root.buttonNames[i])) names.push(tr.t(keys[root.buttonNames[i]]))
    return tr.t("diagram.pressed").arg(names.length ? names.join(" + ") : tr.t("diagram.pressedNone"))
  }
  readonly property bool anyDown: root.isDown("click") || root.isDown("app") || root.isDown("home")
    || root.isDown("vol_up") || root.isDown("vol_down")

  // Survives the daemon's atomic rename (checked with quickshell 0.3.2), but
  // not a runtime directory that did not exist yet when the watch started; a
  // reload() then sets the watch up again, so retry while the file is missing.
  FileView {
    id: buttonsFile
    path: root.buttonsPath
    watchChanges: true
    printErrors: false
    onLoaded: { root.buttonsMissing = false; root.applyButtons(text()) }
    onLoadFailed: { root.buttonsMissing = true; root.applyButtons("") }
    onFileChanged: reload()
  }
  Timer {
    interval: 2000
    repeat: true
    triggeredOnStart: true
    running: root.opened && root.buttonsMissing && root.buttonsPath !== ""
    onTriggered: buttonsFile.reload()
  }

  function round2(v) { return Math.round(Number(v) * 100) / 100 }

  // Snap a slider value to its step grid (PanelSlider drags continuously).
  function snap(v, minimum, step) {
    return root.round2(minimum + Math.round((Number(v) - minimum) / step) * step)
  }

  // Write one setting; a failure shows under the settings it belongs to
  // (`air`: the Air mouse section).
  property string settingsError: ""
  function setSetting(path, value, air) {
    if (!root.host) return
    root.host.configSet(path, value, function(result) {
      if (air) root.airError = result.ok ? "" : result.error
      else root.settingsError = result.ok ? "" : result.error
    })
  }

  // Air mouse runtime commands; a failure shows under the Air mouse section.
  property string airError: ""
  property bool airBusy: false
  // Optimistic switch position (true/false) from a click until status `air`
  // agrees, the command fails, or airDesiredTimeout clears it; null otherwise.
  // The daemon applies the request on its own poll, so status lags the click.
  property var airDesired: null
  readonly property bool airChecked: airDesired !== null ? airDesired : airActive
  onAirActiveChanged: if (root.airDesired !== null && root.airActive === root.airDesired) root.airDesired = null
  onConnectedChanged: if (!root.connected) root.airDesired = null
  function airDone(result) {
    root.airBusy = false
    if (result.ok) {
      root.airError = ""
      if (root.airDesired !== null && root.airActive === root.airDesired) root.airDesired = null
    } else {
      root.airError = result.error
      root.airDesired = null
    }
  }
  function setAir(on) {
    if (!root.host || root.airBusy) return
    root.airBusy = true
    root.airDesired = on
    airDesiredTimeout.restart()
    root.host.setAir(on, root.airDone)
  }
  Timer {
    id: airDesiredTimeout
    interval: 3000
    repeat: false
    onTriggered: root.airDesired = null
  }
  function recenterAir() {
    if (root.host) root.host.recenterAir(function(result) {
      root.airError = result.ok ? "" : result.error
    })
  }

  function resetDefaults() {
    if (!root.host) return
    var report = function(result) { if (!result.ok) root.settingsError = result.error }
    root.settingsError = ""
    root.airError = ""
    root.host.configSet("buttons", Presets.DEFAULT_BUTTONS, report)
    root.host.configSet("pointer", Presets.DEFAULT_POINTER, report)
    root.host.configSet("scroll", Presets.DEFAULT_SCROLL, report)
    // hold_ms first: the queue is sequential, so long_ms 1500 > hold_ms holds.
    root.host.configSet("hold_ms", Presets.DEFAULT_HOLD_MS, report)
    root.host.configSet("long_ms", Presets.DEFAULT_LONG_MS, report)
    root.host.configSet("air", Presets.DEFAULT_AIR, report)
    root.host.configSet("air_buttons", Presets.DEFAULT_AIR_BUTTONS, report)
  }

  function open() {
    root.controller.show()
    if (root.host) root.host.refreshAll()
  }

  function close() { root.controller.hide() }
  function toggle() { root.opened ? root.close() : root.open() }

  function switchPanel(direction) {
    if (root.bar && typeof root.bar.switchPanelFrom === "function")
      return root.bar.switchPanelFrom(root.barIdentity, direction)
    return false
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened && root.anchorItem !== null
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(420))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      implicitHeight: column.implicitHeight
      blocked: rowClick.editing || rowAppTap.editing || rowAppHold.editing || rowAppLong.editing
        || rowHomeTap.editing || rowHomeHold.editing || rowHomeLong.editing
        || rowVolUp.editing || rowVolDown.editing || rowAirHomeTap.editing
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }

      Flickable {
        id: scroller
        anchors.fill: parent
        contentWidth: width
        contentHeight: column.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height

        Column {
          id: column
          width: scroller.width
          spacing: Style.space(12)

          // ---------- Header: title · status · on/off ----------
          Item {
            width: parent.width
            implicitHeight: Math.max(headerLabels.implicitHeight, powerSwitch.implicitHeight)

            Column {
              id: headerLabels
              anchors.left: parent.left
              anchors.right: powerSwitch.visible ? powerSwitch.left : parent.right
              anchors.rightMargin: Style.space(12)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(2)

              PlainText {
                width: parent.width
                text: tr.t("title")
                color: root.fg
                font.family: root.fontFamily
                font.pixelSize: Style.font.title
                font.bold: true
              }

              PlainText {
                width: parent.width
                text: root.stateLabel
                color: root.daemonState === "error" ? Commons.Color.urgent : Qt.darker(root.fg, 1.4)
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
              }
            }

            ToggleSwitch {
              id: powerSwitch
              visible: root.settingsReady
              checked: root.host ? root.host.enabledFlag : false
              foreground: root.fg
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              onToggled: if (root.host) root.host.setEnabled(!checked)

              PanelToolTip {
                visible: powerSwitch.containsMouse
                text: tr.t("toggle.hint")
                fontFamily: root.fontFamily
              }
            }
          }

          // The daemon's own error text (status `error`), shown verbatim. Also
          // under "stopped": a daemon that exited on an error (e.g. /dev/uinput)
          // leaves its reason as `stopped` + `error`.
          PlainText {
            visible: (root.view === "full" || root.view === "stopped") && root.daemonError !== ""
            width: parent.width
            text: root.daemonError
            color: Commons.Color.urgent
            font.family: root.fontFamily
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            maximumLineCount: 4
          }

          // ---------- Setup needed ----------
          PlainText {
            visible: root.view === "setup"
            width: parent.width
            text: tr.t("setup.explain")
            color: root.fg
            font.family: root.fontFamily
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
          }

          Button {
            visible: root.view === "setup"
            text: tr.t("action.finishSetup")
            foreground: root.fg
            fontFamily: root.fontFamily
            bordered: true
            onClicked: if (root.host) root.host.finishSetup()
          }

          // ---------- Daemon stopped ----------
          PlainText {
            visible: root.view === "stopped"
            width: parent.width
            text: tr.t("stopped.explain")
            color: root.fg
            font.family: root.fontFamily
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
          }

          Button {
            visible: root.view === "stopped"
            text: tr.t("action.startDaemon")
            foreground: root.fg
            fontFamily: root.fontFamily
            bordered: true
            onClicked: if (root.host) root.host.startDaemon()
          }

          // ---------- Version mismatch ----------
          PlainText {
            visible: root.view === "mismatch"
            width: parent.width
            text: tr.t("mismatch.explain")
              .arg(root.host ? root.host.daemonVersion : "")
              .arg(root.host ? root.host.manifestVersion : "")
            color: root.fg
            font.family: root.fontFamily
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
          }

          Button {
            visible: root.view === "mismatch"
            text: tr.t("action.restartDaemon")
            foreground: root.fg
            fontFamily: root.fontFamily
            bordered: true
            onClicked: if (root.host) root.host.restartDaemon()
          }

          // ---------- Full panel ----------
          Row {
            visible: root.view === "full"
            spacing: Style.spacing.controlGap

            Button {
              text: tr.t("action.pair")
              foreground: root.fg
              fontFamily: root.fontFamily
              bordered: true
              // Prominent until a controller is saved.
              active: !root.paired
              onClicked: if (root.host) root.host.pair()
            }

            Button {
              visible: root.paired
              text: tr.t("action.forget")
              foreground: root.fg
              fontFamily: root.fontFamily
              bordered: true
              onClicked: if (root.host) root.host.forget()
            }
          }

          // Result of the last pair / forget / start / restart / on-off.
          PlainText {
            visible: root.actionError !== ""
            width: parent.width
            text: root.actionError
            color: Commons.Color.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
            elide: Text.ElideNone
          }

          PlainText {
            visible: root.view === "full" && root.config === null
            width: parent.width
            text: root.host && root.host.configError !== "" ? root.host.configError : tr.t("config.loading")
            color: root.host && root.host.configError !== "" ? Commons.Color.urgent : root.fg
            opacity: root.host && root.host.configError !== "" ? 1 : 0.6
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            font.family: root.fontFamily
          }

          PanelSeparator {
            visible: root.settingsReady
            foreground: root.fg
          }

          Column {
            visible: root.settingsReady
            width: parent.width
            spacing: Style.space(6)

            SliderRow {
              label: tr.t("slider.pointerSpeed")
              path: "pointer.speed"
              minimum: 0.1; maximum: 5; step: 0.1
              value: root.cfg("pointer", "speed", 1.0)
            }
            SliderRow {
              label: tr.t("slider.acceleration")
              path: "pointer.accel"
              minimum: 0; maximum: 2; step: 0.1
              value: root.cfg("pointer", "accel", 0.5)
            }
            SliderRow {
              label: tr.t("slider.scrollSpeed")
              path: "scroll.speed"
              minimum: 0.1; maximum: 5; step: 0.1
              value: root.cfg("scroll", "speed", 1.0)
            }
            SliderRow {
              label: tr.t("slider.scrollEdge")
              hint: tr.t("slider.scrollEdgeOff")
              path: "scroll.edge"
              minimum: 0; maximum: 0.45; step: 0.05
              value: root.cfg("scroll", "edge", 0.2)
            }

            Item {
              width: parent.width
              implicitHeight: naturalSwitch.implicitHeight

              PlainText {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                text: tr.t("toggle.naturalScroll")
                color: root.fg
                font.family: root.fontFamily
              }

              ToggleSwitch {
                id: naturalSwitch
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                checked: root.cfg("scroll", "natural", false)
                foreground: root.fg
                onToggled: root.setSetting("scroll.natural", !checked)
              }
            }
          }

          PlainText {
            visible: root.view === "full" && root.settingsError !== ""
            width: parent.width
            text: root.settingsError
            color: Commons.Color.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            wrapMode: Text.Wrap
            elide: Text.ElideNone
          }

          PanelSeparator {
            visible: root.settingsReady
            foreground: root.fg
          }

          // ---------- Air mouse ----------
          Column {
            visible: root.settingsReady
            width: parent.width
            spacing: Style.space(6)

            PanelSectionHeader {
              text: tr.t("section.air")
              foreground: root.fg
              fontFamily: root.fontFamily
            }

            // On/off (runtime, status `air`) and Recentre: live controller only.
            Item {
              width: parent.width
              implicitHeight: Math.max(airSwitch.implicitHeight, recenterButton.implicitHeight)

              PlainText {
                anchors.left: parent.left
                anchors.right: recenterButton.left
                anchors.rightMargin: Style.spacing.controlGap
                anchors.verticalCenter: parent.verticalCenter
                text: tr.t("toggle.air")
                color: root.fg
                font.family: root.fontFamily
              }

              Button {
                id: recenterButton
                anchors.right: airSwitch.left
                anchors.rightMargin: Style.spacing.controlGap
                anchors.verticalCenter: parent.verticalCenter
                enabled: root.connected
                opacity: enabled ? 1 : 0.4
                text: tr.t("action.recenter")
                foreground: root.fg
                fontFamily: root.fontFamily
                bordered: true
                onClicked: root.recenterAir()
              }

              ToggleSwitch {
                id: airSwitch
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                enabled: root.connected
                opacity: enabled ? 1 : 0.4
                checked: root.airChecked
                busy: root.airBusy
                foreground: root.fg
                onToggled: root.setAir(!checked)
              }
            }

            SliderRow {
              label: tr.t("slider.airRange")
              path: "air.range"
              air: true
              snapped: true
              minimum: 8; maximum: 60; step: 1
              decimals: 0
              format: tr.t("unit.degrees")
              value: root.cfg("air", "range", 25)
            }
            SliderRow {
              label: tr.t("slider.airSmoothing")
              path: "air.smoothing"
              air: true
              snapped: true
              minimum: 0.05; maximum: 1.0; step: 0.05
              value: root.cfg("air", "smoothing", 0.5)
            }
            SliderRow {
              label: tr.t("slider.airIdleOff")
              hint: tr.t("slider.airIdleOffNever")
              path: "air.idle_off_s"
              air: true
              snapped: true
              minimum: 0; maximum: 600; step: 10
              decimals: 0
              format: tr.t("unit.seconds")
              value: root.cfg("air", "idle_off_s", 60)
            }

            PlainText {
              visible: root.airError !== ""
              width: parent.width
              text: root.airError
              color: Commons.Color.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              wrapMode: Text.Wrap
              elide: Text.ElideNone
            }
          }

          PanelSeparator {
            visible: root.settingsReady
            foreground: root.fg
          }

          // ---------- Buttons ----------
          Column {
            visible: root.settingsReady
            width: parent.width
            spacing: Style.space(6)

            Item {
              width: parent.width
              implicitHeight: Math.max(buttonsHeader.implicitHeight, pressedLine.implicitHeight)

              PanelSectionHeader {
                id: buttonsHeader
                anchors.left: parent.left
                anchors.bottom: parent.bottom
                text: tr.t("section.buttons")
                foreground: root.fg
                fontFamily: root.fontFamily
              }

              PlainText {
                id: pressedLine
                anchors.right: parent.right
                anchors.left: buttonsHeader.right
                anchors.leftMargin: Style.spacing.controlGap
                anchors.baseline: buttonsHeader.baseline
                horizontalAlignment: Text.AlignRight
                text: root.pressedText
                color: root.anyDown ? Commons.Color.accent : Commons.Color.muted
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: root.anyDown
              }
            }

            ControllerDiagram {
              width: parent.width
              strings: tr
              pressed: root.buttonState
              live: root.connected
              fontFamily: root.fontFamily
            }

            Item { width: 1; height: Style.space(4) }

            MappingRow {
              id: rowClick
              pressed: root.isDown("click")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              title: tr.t("button.click")
              path: "buttons.click.press"
              action: root.slot("click", "press")
            }
            MappingRow {
              id: rowAppTap
              pressed: root.isDown("app")
              subtitle: tr.t("diagram.appHint")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              title: tr.t("button.app")
              slotLabel: tr.t("slot.tap")
              path: "buttons.app.tap"
              action: root.slot("app", "tap")
            }
            MappingRow {
              id: rowAppHold
              pressed: root.isDown("app")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              slotLabel: tr.t("slot.hold")
              path: "buttons.app.hold"
              action: root.slot("app", "hold")
            }
            MappingRow {
              id: rowAppLong
              pressed: root.isDown("app")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              slotLabel: tr.t("slot.longHold")
              path: "buttons.app.long"
              action: root.slot("app", "long")
            }
            MappingRow {
              id: rowHomeTap
              pressed: root.isDown("home")
              subtitle: tr.t("diagram.homeHint")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              title: tr.t("button.home")
              slotLabel: tr.t("slot.tap")
              path: "buttons.home.tap"
              action: root.slot("home", "tap")
            }
            MappingRow {
              id: rowHomeHold
              pressed: root.isDown("home")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              slotLabel: tr.t("slot.hold")
              path: "buttons.home.hold"
              action: root.slot("home", "hold")
            }
            MappingRow {
              id: rowHomeLong
              pressed: root.isDown("home")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              slotLabel: tr.t("slot.longHold")
              path: "buttons.home.long"
              action: root.slot("home", "long")
            }
            MappingRow {
              id: rowVolUp
              pressed: root.isDown("vol_up")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              title: tr.t("button.volUp")
              slotLabel: tr.t("slot.tap")
              path: "buttons.vol_up.tap"
              action: root.slot("vol_up", "tap")
            }
            MappingRow {
              id: rowVolDown
              pressed: root.isDown("vol_down")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              title: tr.t("button.volDown")
              slotLabel: tr.t("slot.tap")
              path: "buttons.vol_down.tap"
              action: root.slot("vol_down", "tap")
            }

            Item { width: 1; height: Style.space(4) }

            // Overrides while the air mouse is on; "Same as normal" falls back
            // to the row above. Only this row writes under `air_buttons`.
            MappingRow {
              id: rowAirHomeTap
              pressed: root.isDown("home")
              width: parent.width
              host: root.host
              strings: tr
              foreground: root.fg
              fontFamily: root.fontFamily
              slotWidth: root.slotWidth
              allowInherit: true
              title: tr.t("button.inAir")
              slotLabel: tr.t("slot.homeTap")
              path: "air_buttons.home.tap"
              action: root.airSlot("home", "tap")
            }

            Item { width: 1; height: Style.space(4) }

            Button {
              anchors.right: parent.right
              text: tr.t("action.reset")
              foreground: root.fg
              fontFamily: root.fontFamily
              bordered: true
              onClicked: root.resetDefaults()
            }
          }
        }
      }
    }
  }

  // Label · slider · value. Sends `config set` once, on release.
  component SliderRow: Item {
    id: sliderRow
    property string label: ""
    property string hint: ""
    property string path: ""
    property real value: 0
    property real minimum: 0
    property real maximum: 1
    property real step: 0.1
    property bool air: false          // errors show under the Air mouse section
    property int decimals: 2
    property string format: "%1"      // e.g. "%1°", "%1 s"
    // Snap values to `step` (minimum + k·step). The v0.1 sliders leave it off
    // and keep their original two-decimal behaviour.
    property bool snapped: false
    function shown(v) {
      return sliderRow.snapped ? root.snap(v, sliderRow.minimum, sliderRow.step) : root.round2(v)
    }

    width: parent ? parent.width : 0
    implicitHeight: Math.max(slider.implicitHeight, sliderLabel.implicitHeight)

    PlainText {
      id: sliderLabel
      width: Style.space(110)
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      text: sliderRow.label
      color: root.fg
      font.family: root.fontFamily
    }

    PanelSlider {
      id: slider
      bar: root.bar
      anchors.left: sliderLabel.right
      anchors.right: valueText.left
      anchors.leftMargin: Style.spacing.controlGap
      anchors.rightMargin: Style.spacing.controlGap
      anchors.verticalCenter: parent.verticalCenter
      minimum: sliderRow.minimum
      maximum: sliderRow.maximum
      step: sliderRow.step
      value: sliderRow.value
      onReleased: function(v) {
        var next = sliderRow.shown(v)
        if (next !== root.round2(sliderRow.value)) root.setSetting(sliderRow.path, next, sliderRow.air)
      }
    }

    PlainText {
      id: valueText
      width: Style.space(70)
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      horizontalAlignment: Text.AlignRight
      text: sliderRow.hint !== "" && sliderRow.shown(slider.liveValue) === 0
        ? sliderRow.hint
        : sliderRow.format.arg(Commons.I18n.formatNumber(sliderRow.shown(slider.liveValue), sliderRow.decimals))
      color: root.fg
      opacity: 0.7
      font.family: root.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
