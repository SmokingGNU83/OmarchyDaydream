import QtQuick
import qs.Commons

// Every label in this plugin. PlainText so status, error and config strings
// that came from outside the shell can never be read as rich text.
Text {
  textFormat: Text.PlainText
  font.family: Style.font.family
  font.pixelSize: Style.font.bodySmall
  elide: Text.ElideRight
}
