import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ComboBox {
    id: choice
    implicitHeight: Math.max(35,contentItem.implicitHeight + 12)
    leftPadding: 10
    background: Rectangle {
        radius: 6
        color: choice.hovered ? look.colors.hover : look.colors.button
        border.width: choice.visualFocus ? 2 : 1
        border.color: choice.visualFocus ? look.colors.accent : look.colors.line
    }
}
