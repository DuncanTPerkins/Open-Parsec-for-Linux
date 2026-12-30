import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

SpinBox {
    id: spin
    background: Rectangle {
        color: look.colors.field; radius: 6
        border.width: spin.activeFocus ? 2 : 1
        border.color: spin.activeFocus ? look.colors.accent : Qt.tint(look.colors.field, Qt.alpha(look.colors.text, 0.28))
    }
    editable: true
    from: 1; to: 2000
    implicitWidth: 114
    implicitHeight: 34
    locale: Qt.locale("C")
    textFromValue: function(value, locale) { return String(value) }
}
