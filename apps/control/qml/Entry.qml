import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

TextField {
    id: field
    implicitHeight: Math.max(35,contentHeight + 16)
    leftPadding: 10; rightPadding: 10
    selectByMouse: true
    background: Rectangle {
        radius: 6
        color: look.colors.field
        border.width: field.activeFocus ? 2 : 1
        border.color: field.activeFocus ? look.colors.accent : Qt.tint(look.colors.field, Qt.alpha(look.colors.text, 0.28))
    }
}
