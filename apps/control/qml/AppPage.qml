import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ScrollView {
    id: page
    default property alias items: body.data
    contentWidth: availableWidth
    clip: true
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    function t(text) { return panel.trText(text) }
    ColumnLayout {
        id: body
        width: page.availableWidth
        spacing: 16
        Item { implicitHeight: 1 }
        // Each page supplies its own full-width sections.
    }
    leftPadding: width < 730 ? 16 : 26
    rightPadding: leftPadding
    bottomPadding: 22
}
