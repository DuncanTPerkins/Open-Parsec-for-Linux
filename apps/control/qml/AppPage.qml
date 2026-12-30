import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ScrollView {
    id: page
    default property alias items: body.data
    contentWidth: availableWidth
    clip: true
    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
    function focusFirst() {
        contentItem.contentY = 0
        function visit(item) {
            if (!item.enabled || !item.visible) return false
            if (item.activeFocusOnTab) {
                item.forceActiveFocus(Qt.TabFocusReason)
                return true
            }
            for (const child of item.children)
                if (visit(child)) return true
            return false
        }
        visit(body)
    }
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
