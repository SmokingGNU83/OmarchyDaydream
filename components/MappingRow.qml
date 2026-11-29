import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "../Presets.js" as Presets

// One button slot (e.g. App · hold): a dropdown of presets plus "Key combo…"
// and "Command…". Picking a preset saves it at once; picking one of the two
// custom entries reveals a field that saves on Enter. Every write goes through
// host.configSet (`omarchy-daydream config set`), and a rejected value shows
// its error under the row while the field keeps what was typed.
// `pressed` tints the row in the theme accent while its physical button is
// down, so the controller diagram and the mapping line up.
Item {
  id: row

  required property var host        // BarWidget.qml
  required property var strings     // Commons.Translations
  property string title: ""         // button name; empty on a second slot row
  property string subtitle: ""      // e.g. "upper round button", under the title
  property string slotLabel: ""     // "tap" / "hold" text; empty for click
  property bool pressed: false      // this row's button is down right now
  property string path: ""          // e.g. "buttons.app.hold"
  property var action: null         // the slot's current config value
  property color foreground: Commons.Color.foreground
  property string fontFamily: Style.font.family
  property real titleWidth: Style.space(110)
  property real slotWidth: Style.space(36)
  // Offer "Same as normal" ({"type":"inherit"}). Only for rows whose path is
  // under `air_buttons`; the daemon rejects inherit anywhere else.
  property bool allowInherit: false

  // A custom entry picked but not yet saved: Presets.KEY_COMBO / COMMAND / "".
  property string pending: ""
  property string errorText: ""

  readonly property string current: Presets.presetFor(action)
  readonly property string choice: pending !== "" ? pending : current
  readonly property bool custom: choice === Presets.KEY_COMBO || choice === Presets.COMMAND
  // The panel's key catcher stands aside while this row owns the keyboard.
  readonly property bool editing: field.activeFocus || dropdown.popupOpen

  readonly property var options: {
    var out = []
    if (row.allowInherit)
      out.push({ value: Presets.INHERIT.id, label: row.strings.t(Presets.INHERIT.label) })
    for (var i = 0; i < Presets.PRESETS.length; i++)
      out.push({ value: Presets.PRESETS[i].id, label: row.strings.t(Presets.PRESETS[i].label) })
    out.push({ value: Presets.KEY_COMBO, label: row.strings.t("custom.keyCombo") })
    out.push({ value: Presets.COMMAND, label: row.strings.t("custom.command") })
    return out
  }

  implicitHeight: content.implicitHeight

  // Show the saved custom value whenever the config changes underneath us,
  // unless the user is mid-edit.
  onActionChanged: syncField()
  Component.onCompleted: syncField()

  function syncField() {
    if (!field.activeFocus) field.text = Presets.customText(row.action, row.choice)
  }

  function choose(id) {
    row.errorText = ""
    if (id === Presets.KEY_COMBO || id === Presets.COMMAND) {
      row.pending = id === row.current ? "" : id
      field.text = Presets.customText(row.action, id)
      field.forceActiveFocus()
      return
    }
    row.pending = ""
    var preset = Presets.presetById(id)
    if (!preset) return
    row.host.configSet(row.path, preset.action, function(result) {
      if (!result.ok) row.errorText = result.error
    })
  }

  function commit() {
    var text = String(field.text)
    if (text.trim() === "") return
    var value = Presets.customAction(row.choice, text)
    row.host.configSet(row.path, value, function(result) {
      if (result.ok) {
        row.errorText = ""
        row.pending = ""
        field.focus = false
      } else {
        row.errorText = result.error
      }
    })
  }

  Rectangle {
    anchors.fill: parent
    radius: Style.cornerRadius
    color: row.pressed ? Util.alpha(Commons.Color.accent, 0.12) : "transparent"
  }

  Column {
    id: content
    width: row.width
    spacing: Style.spacing.labelGap

    Row {
      width: row.width
      spacing: Style.spacing.controlGap

      Column {
        width: row.titleWidth
        anchors.verticalCenter: parent.verticalCenter

        PlainText {
          width: parent.width
          text: row.title
          color: row.pressed ? Commons.Color.accent : row.foreground
          font.family: row.fontFamily
          font.bold: row.pressed
        }

        PlainText {
          visible: row.subtitle !== ""
          width: parent.width
          text: row.subtitle
          color: Commons.Color.muted
          font.family: row.fontFamily
          font.pixelSize: Style.font.caption
        }
      }

      PlainText {
        width: row.slotWidth
        anchors.verticalCenter: parent.verticalCenter
        text: row.slotLabel
        color: row.pressed ? Commons.Color.accent : row.foreground
        opacity: row.pressed ? 1 : 0.6
        font.family: row.fontFamily
        font.pixelSize: Style.font.caption
      }

      Dropdown {
        id: dropdown
        width: row.width - row.titleWidth - row.slotWidth - parent.spacing * 2
        showLabel: false
        options: row.options
        value: row.choice
        foreground: row.foreground
        fontFamily: row.fontFamily
        onChanged: function(v) {
          row.choose(v)
          // Dropdown assigns its own value on selection; hand it back to the config.
          dropdown.value = Qt.binding(function() { return row.choice })
        }
      }
    }

    TextField {
      id: field
      visible: row.custom
      x: row.titleWidth + row.slotWidth + Style.spacing.controlGap * 2
      width: row.width - x
      foreground: row.foreground
      font.family: row.fontFamily
      placeholderText: row.choice === Presets.COMMAND
        ? row.strings.t("custom.commandPlaceholder")
        : row.strings.t("custom.keyPlaceholder")
      onAccepted: row.commit()
    }

    PlainText {
      visible: row.errorText !== ""
      x: row.titleWidth + row.slotWidth + Style.spacing.controlGap * 2
      width: row.width - x
      text: row.errorText
      color: Commons.Color.urgent
      font.family: row.fontFamily
      font.pixelSize: Style.font.caption
      wrapMode: Text.Wrap
      elide: Text.ElideNone
    }
  }
}
