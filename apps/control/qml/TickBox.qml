import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

CheckBox {
    id: control
    Accessible.name: control.text
    spacing: 9
    indicator: Rectangle {
        opacity: control.enabled ? 1 : 0.5
        implicitWidth: 18; implicitHeight: 18
        x: control.leftPadding
        y: (control.height - height) / 2
        radius: 4
        color: control.checked ? look.colors.accent : look.colors.field
        border.width: control.visualFocus ? 2 : 1
        border.color: control.visualFocus ? look.colors.text : control.checked ? color : look.colors.dim
        Text {
            anchors.centerIn: parent
            visible: control.checked
            text: "✓"; font.bold: true; font.pixelSize: 14
            color: look.colors.on_accent
        }
    }
}
