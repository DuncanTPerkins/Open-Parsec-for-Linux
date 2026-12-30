import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Label {
    property bool muted: false
    property bool heading: false
    property bool compact: false
    Layout.fillWidth: true
    Layout.minimumWidth: 0
    textFormat: Text.PlainText
    font.bold: heading
    font.pointSize: Qt.application.font.pointSize * (heading ? 1.16 : compact ? 0.92 : 1)
    color: muted ? look.colors.dim : look.colors.text
    wrapMode: Text.Wrap
    verticalAlignment: Text.AlignVCenter
}
