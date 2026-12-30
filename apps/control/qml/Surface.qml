import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Pane {
    id: box
    default property alias items: column.data
    Layout.fillWidth: true
    padding: 19
    contentItem: ColumnLayout { id: column; spacing: 12 }
    background: Rectangle { radius: 11; color: look.colors.card; border.color: look.colors.line }
}
