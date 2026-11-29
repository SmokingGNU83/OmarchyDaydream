import QtQuick
import qs.Commons
import qs.Commons as Commons

// Labelled outline of the Daydream controller, drawn from Rectangles. The part
// whose button is down lights up in the theme accent, with its label and
// leader line. Geometry follows the approved mockup: a 416 x 330 box, scaled to
// the real width with its aspect kept. Positions are fixed rather than
// mirrored in right-to-left languages: this is a picture of a physical object
// whose volume rocker really is on the right edge.
Item {
  id: diagram

  required property var strings     // Commons.Translations
  // {click, app, home, vol_up, vol_down}: true while that button is down.
  property var pressed: ({})
  // Highlights show only while the controller is connected.
  property bool live: false
  property string fontFamily: Style.font.family

  readonly property real s: width / 416
  function u(v) { return v * diagram.s }
  function on(id) { return diagram.live && !!diagram.pressed && diagram.pressed[id] === true }

  readonly property color accent: Commons.Color.accent
  readonly property color outline: Commons.Color.muted
  readonly property color textColor: Commons.Color.foreground
  readonly property color partFill: Commons.Color.background
  readonly property color bodyFill: Qt.tint(Commons.Color.background, Util.alpha(Commons.Color.foreground, 0.05))
  readonly property color lineColor: Util.alpha(Commons.Color.muted, 0.45)
  readonly property real stroke: Math.max(1, Math.round(diagram.u(2)))
  readonly property real glow: diagram.u(6)

  // Tall enough for the hint below the Home label even with large fonts.
  implicitHeight: Math.max(diagram.u(330),
    homeLabel.y + homeLabel.implicitHeight + diagram.u(10) + hint.implicitHeight + diagram.u(16))

  Rectangle {
    anchors.fill: parent
    radius: Style.cornerRadius
    color: Qt.darker(Commons.Color.background, 1.15)
    border.width: 1
    border.color: Util.alpha(Commons.Color.muted, 0.3)
  }

  // Volume rocker, drawn under the body so only its outer half shows past the
  // right edge: + on top, from about halfway up the touchpad to just above App.
  Part {
    x: diagram.u(186); y: diagram.u(76)
    width: diagram.u(16); height: diagram.u(33)
    rightRadius: diagram.u(5)
    lit: diagram.on("vol_up")
  }
  Part {
    x: diagram.u(186); y: diagram.u(111)
    width: diagram.u(16); height: diagram.u(33)
    rightRadius: diagram.u(5)
    lit: diagram.on("vol_down")
  }

  // Body pebble.
  Rectangle {
    x: diagram.u(70); y: diagram.u(14)
    width: diagram.u(124); height: diagram.u(300)
    topLeftRadius: diagram.u(62); topRightRadius: diagram.u(62)
    bottomLeftRadius: diagram.u(56); bottomRightRadius: diagram.u(56)
    color: diagram.bodyFill
    border.width: diagram.stroke
    border.color: diagram.outline
  }

  // Touchpad, App (upper), Home (lower).
  Part {
    x: diagram.u(82); y: diagram.u(26)
    width: diagram.u(100); height: width
    leftRadius: width / 2; rightRadius: width / 2
    lit: diagram.on("click")
  }
  Part {
    x: diagram.u(114); y: diagram.u(148)
    width: diagram.u(36); height: width
    leftRadius: width / 2; rightRadius: width / 2
    lit: diagram.on("app")
  }
  Part {
    x: diagram.u(114); y: diagram.u(204)
    width: diagram.u(36); height: width
    leftRadius: width / 2; rightRadius: width / 2
    lit: diagram.on("home")
  }

  // Leader lines end at x 230; labels and the hint start at x 236 (the mockup
  // had 264; moved left so "slide · click · edge-scroll" fits at panel width).
  Leader { x: diagram.u(182); lineY: diagram.u(75); lit: diagram.on("click") }
  Leader { x: diagram.u(202); lineY: diagram.u(120); lit: diagram.on("vol_up") || diagram.on("vol_down") }
  Leader { x: diagram.u(150); lineY: diagram.u(166); lit: diagram.on("app") }
  Leader { x: diagram.u(150); lineY: diagram.u(222); lit: diagram.on("home") }

  PartLabel {
    lineY: diagram.u(75)
    title: diagram.strings.t("diagram.touchpad")
    detail: diagram.strings.t("diagram.touchpadHint")
    lit: diagram.on("click")
  }
  PartLabel {
    lineY: diagram.u(120)
    title: diagram.strings.t("diagram.volume")
    detail: diagram.strings.t("diagram.volumeHint")
    lit: diagram.on("vol_up") || diagram.on("vol_down")
  }
  PartLabel {
    lineY: diagram.u(166)
    title: diagram.strings.t("button.app")
    detail: diagram.strings.t("diagram.appHint")
    lit: diagram.on("app")
  }
  PartLabel {
    id: homeLabel
    lineY: diagram.u(222)
    title: diagram.strings.t("button.home")
    detail: diagram.strings.t("diagram.homeHint")
    lit: diagram.on("home")
  }

  // Right column only (x >= 236; the drawing ends at 202, plus its glow).
  PlainText {
    id: hint
    x: diagram.u(236)
    width: diagram.width - x - diagram.u(14)
    anchors.bottom: parent.bottom
    anchors.bottomMargin: diagram.u(16)
    text: diagram.strings.t("diagram.hint")
    color: diagram.outline
    font.family: diagram.fontFamily
    font.pixelSize: Style.font.caption
    wrapMode: Text.WordWrap
    elide: Text.ElideNone
  }

  // A button outline with a soft accent glow while lit. Corner radii are given
  // per side so the rocker can be round on its outer edge only.
  component Part: Item {
    id: part
    property bool lit: false
    property real leftRadius: 0
    property real rightRadius: 0

    Rectangle {
      visible: part.lit
      anchors.fill: parent
      anchors.margins: -diagram.glow
      topLeftRadius: part.leftRadius + diagram.glow; bottomLeftRadius: topLeftRadius
      topRightRadius: part.rightRadius + diagram.glow; bottomRightRadius: topRightRadius
      color: Util.alpha(diagram.accent, 0.12)
    }
    Rectangle {
      visible: part.lit
      anchors.fill: parent
      anchors.margins: -diagram.glow / 2
      topLeftRadius: part.leftRadius + diagram.glow / 2; bottomLeftRadius: topLeftRadius
      topRightRadius: part.rightRadius + diagram.glow / 2; bottomRightRadius: topRightRadius
      color: Util.alpha(diagram.accent, 0.2)
    }
    Rectangle {
      anchors.fill: parent
      topLeftRadius: part.leftRadius; bottomLeftRadius: part.leftRadius
      topRightRadius: part.rightRadius; bottomRightRadius: part.rightRadius
      // Opaque, so a lit part's glow never shows through its own face.
      color: part.lit ? Qt.tint(diagram.partFill, Util.alpha(diagram.accent, 0.22)) : diagram.partFill
      border.width: diagram.stroke
      border.color: part.lit ? diagram.accent : diagram.outline
    }
  }

  component Leader: Rectangle {
    property real lineY: 0
    property bool lit: false
    y: lineY - height / 2
    width: diagram.u(230) - x
    height: Math.max(1, Math.round(diagram.u(1)))
    color: lit ? diagram.accent : diagram.lineColor
  }

  // Title centred on its leader line, detail underneath.
  component PartLabel: Column {
    id: label
    property real lineY: 0
    property string title: ""
    property string detail: ""
    property bool lit: false
    x: diagram.u(236)
    y: lineY - labelTitle.implicitHeight / 2
    width: diagram.width - x - diagram.u(8)
    spacing: Style.space(1)

    PlainText {
      id: labelTitle
      width: label.width
      text: label.title
      color: label.lit ? diagram.accent : diagram.textColor
      font.family: diagram.fontFamily
      font.bold: true
    }
    PlainText {
      width: label.width
      text: label.detail
      color: diagram.outline
      font.family: diagram.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
