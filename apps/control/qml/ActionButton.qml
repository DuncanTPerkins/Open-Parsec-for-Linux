import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Button {
    id: button
    Accessible.name: button.text
    property bool primary: false
    property bool danger: false
    readonly property color base: primary ? look.colors.accent : look.colors.button
    leftPadding: 15; rightPadding: 15
    topPadding: 8; bottomPadding: 8
    implicitHeight: Math.max(35, contentItem.implicitHeight + 16)
    implicitWidth: contentItem.implicitWidth + leftPadding + rightPadding
    contentItem: Text {
        text: button.text; font: button.font
        textFormat: Text.PlainText
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignHCenter
        color: !button.enabled ? look.colors.dim : button.primary ? look.colors.on_accent : button.danger ? look.colors.off : look.colors.on_button
    }
    background: Rectangle {
        radius: 7
        color: !button.enabled ? look.colors.inset : button.down ? Qt.darker(button.base, 1.15) :
               button.hovered ? (button.primary ? Qt.lighter(button.base, 1.1) : look.colors.hover) : button.base
        border.width: button.visualFocus ? 2 : 1
        border.color: button.visualFocus ? look.colors.text : button.primary && button.enabled ? color : look.colors.line
    }
}
