import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Switch {
    id: control
    Accessible.name: control.text
    spacing: 10
    implicitHeight: Math.max(34, contentItem.implicitHeight + 8)
    indicator: Rectangle {
        implicitWidth: 42; implicitHeight: 24
        x: control.text ? control.leftPadding : (control.width - width) / 2
        y: (control.height - height) / 2
        radius: height / 2
        opacity: control.enabled ? 1 : 0.55
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? look.colors.text : control.checked ? color : look.colors.dim
        color: control.checked ? look.colors.accent : look.colors.field
        Rectangle {
            width: 16; height: 16; radius: 8
            y: 4
            x: 4 + control.visualPosition * (parent.width - width - 8)
            color: control.checked ? look.colors.on_accent : look.colors.dim
        }
    }
}
