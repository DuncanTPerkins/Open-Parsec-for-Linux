import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    function t(text) { return panel.trText(text) }
    function focusFirst() { filter.forceActiveFocus(Qt.TabFocusReason) }
    spacing: 12
    RowLayout {
        Layout.topMargin: 14; Layout.leftMargin: 18; Layout.rightMargin: 18
        Entry { id: filter; Accessible.name: t("Filter…"); placeholderText: t("Filter…"); Layout.fillWidth: true; selectByMouse: true }
        TickBox { id: quiet; text: t("Hide repetitive lines"); checked: true }
        TickBox { id: follow; text: t("Follow"); onToggled: panel.followLog(checked) }
        ActionButton { text: t("Refresh"); onClicked: panel.refresh_log() }
    }
    ScrollView {
        id: scroll; Layout.margins: 14; Layout.topMargin: 0
        Layout.fillWidth: true; Layout.fillHeight: true; clip: true
        TextArea {
            id: output; Accessible.name: t("Log"); objectName: "journalOutput"
            selectByMouse: true; readOnly: true; padding: 14
            wrapMode: TextEdit.Wrap; textFormat: TextEdit.PlainText
            font.family: "monospace"
            text: { let lines = panel.journal; return panel.filtered(filter.text,quiet.checked) }
            onTextChanged: if (follow.checked || !filter.text) cursorPosition = length
        }
    }
}
