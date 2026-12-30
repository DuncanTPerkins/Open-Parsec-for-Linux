import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ApplicationWindow {
    id: win
    objectName: "OpenParsec"
    title: panel.issues.length ? "Open Parsec (!)" : "Open Parsec"
    width: Math.min(1100, Screen.desktopAvailableWidth * 0.94)
    height: Math.min(760, Screen.desktopAvailableHeight * 0.93)
    minimumWidth: 740; minimumHeight: 515
    color: look.colors.window
    palette.window: c.window
    palette.windowText: c.text
    palette.base: c.field
    palette.alternateBase: c.card
    palette.text: c.text
    palette.button: c.button
    palette.buttonText: c.on_button
    palette.placeholderText: c.dim
    palette.highlight: c.accent
    palette.highlightedText: c.on_accent
    palette.toolTipBase: c.card
    palette.toolTipText: c.text
    palette.mid: c.line
    palette.light: c.hover
    palette.dark: c.line
    palette.disabled.text: c.dim
    palette.disabled.buttonText: c.dim
    palette.disabled.windowText: c.dim
    property var s: panel.status
    property var c: look.colors
    property var live: panel.live
    property var config: panel.settings
    property bool compact: width < 955
    readonly property bool inWizard: s.sandbox && s.available && ["login","start","verify"].includes(s.step)
    readonly property string phase: panel.access.phase
    readonly property bool portalStep: ["request","confirm","sharing"].includes(phase)
    readonly property string sharedFeatures: [t(s.remoteInput ? "Keyboard and mouse" : "View only"),
        s.sharedAudio ? t("Desktop audio") : "", s.sharedClipboard ? t("Clipboard") : ""].filter(Boolean).join("  ·  ")
    // Keep the monitor order when the user moves between setup and the dialog.
    property string mainKey: ""
    property string secondKey: ""
    function showAccess() {
        panel.check_host()
        readiness.open()
    }
    readonly property var routes: ["home","screens","profiles","sessions","audio","journal","host","settings"]
    readonly property var titles: ["Dashboard","Screens","Profiles","Sessions","Audio","Log","Host","Settings"]
    property int current: 0
    function t(text) { return panel.trText(text) }
    function navigate(key) {
        current = routes.indexOf(key)
        panel.selected(key)
    }
    function confirm(title, message, action, danger, callback) {
        question.title = title
        question.body = message
        question.action = action
        question.danger = danger
        question.callback = callback
        question.open()
    }
    onVisibleChanged: panel.visibility(visible)
    onClosing: function(event) { event.accepted = false; panel.close(false) }
    Connections {
        target: panel
        function onPageRequested(key) { win.navigate(key) }
        function onModeRequested(label) {
            mode.label = label; mode.remaining = 15; mode.open()
        }
    }
    RowLayout {
        anchors.fill: parent
        spacing: 0
        Rectangle {
            visible: s.available
            Layout.preferredWidth: compact ? 70 : 216
            Layout.fillHeight: true
            color: c.side
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 11
                spacing: 5
                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 58
                    Layout.leftMargin: compact ? 6 : 9
                    spacing: 11
                    Image { source: "../assets/openparsec.png"; sourceSize: Qt.size(36,36) }
                    Caption { text: "Open Parsec"; heading: true; visible: !win.compact }
                }
                Repeater {
                    model: routes
                    ItemDelegate {
                        id: nav
                        required property int index
                        required property string modelData
                        objectName: "nav-" + modelData
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(win.height < 580 ? 36 : 43, implicitHeight)
                        highlighted: current === index
                        text: win.t(win.titles[index])
                        Accessible.name: text
                        display: compact ? AbstractButton.IconOnly : AbstractButton.TextBesideIcon
                        icon.source: "icons/" + modelData + ".svg"
                        icon.width: 21; icon.height: 21
                        spacing: 13
                        icon.color: highlighted ? c.on_accent : c.text
                        palette.text: icon.color
                        palette.windowText: icon.color
                        palette.buttonText: icon.color
                        palette.highlightedText: icon.color
                        font.bold: highlighted
                        leftPadding: compact ? 9 : 15
                        background: Rectangle {
                            radius: 8
                            color: nav.highlighted ? c.accent : nav.hovered ? c.hover : "transparent"
                            border.width: nav.visualFocus ? 2 : 0
                            border.color: c.text
                        }
                        ToolTip.visible: hovered && compact
                        ToolTip.text: text
                        onClicked: win.navigate(modelData)
                    }
                }
                Item { Layout.fillHeight: true }
                Divider {}
                RowLayout {
                    Layout.leftMargin: compact ? 18 : 12
                    Layout.preferredHeight: 45
                    spacing: 10
                    Rectangle { implicitWidth: 10; implicitHeight: 10; radius: 5; color: !live.online ? c.dim : panel.issues.length ? c.warn : c.ok }
                    Caption {
                        visible: !win.compact
                        text: !live.online ? t("Offline") : panel.issues.length ? t("Host running") : t("Online")
                        compact: true
                    }
                }
            }
        }
        Rectangle { visible: s.available; implicitWidth: 1; Layout.fillHeight: true; color: c.line }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumWidth: 0
            spacing: 0
            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 24; Layout.rightMargin: 24
                Layout.preferredHeight: 78
                spacing: 9
                Image { visible: !s.available; source: "../assets/openparsec.png"; sourceSize: Qt.size(38,38) }
                Caption {
                    text: s.available ? win.t(titles[current]) : win.t("Host setup")
                    font.pointSize: Qt.application.font.pointSize * 1.55; font.bold: true
                }
                ToolButton {
                    objectName: "permissionWarning"
                    visible: s.available && panel.issues.length > 0
                    text: win.t(win.phase === "confirm" ? "Confirm monitors" :
                                win.phase === "request" ? "Screen access" : "Check access")
                    icon.source: "icons/alert.svg"
                    icon.color: c.warn; icon.width: 19; icon.height: 19
                    display: win.compact ? AbstractButton.IconOnly : AbstractButton.TextBesideIcon
                    spacing: 7; leftPadding: 10; rightPadding: 10
                    implicitHeight: 36
                    palette.buttonText: c.text
                    Accessible.name: text + ". " + panel.issues.join(" ")
                    ToolTip.visible: hovered || visualFocus
                    ToolTip.text: panel.issues.join("\n")
                    background: Rectangle {
                        radius: 7
                        color: parent.hovered ? c.hover : c.inset
                        border.width: parent.visualFocus ? 2 : 1
                        border.color: parent.visualFocus ? c.warn : c.line
                    }
                    onClicked: win.showAccess()
                }
                ActionButton {
                    objectName: "hideToTray"
                    visible: s.available && s.trayAvailable && s.minimizeToTray
                    enabled: !s.busy
                    text: t("Hide to tray")
                    onClicked: panel.hideToTray()
                }
                ActionButton {
                    visible: s.available && live.online && !win.inWizard
                    enabled: !s.busy
                    text: t("Restart")
                    onClicked: panel.service("restart")
                }
                ActionButton {
                    objectName: "serviceButton"
                    visible: s.available && (!win.inWizard || live.online); enabled: !s.busy
                    text: live.online ? t("Stop") : t("Start")
                    primary: !live.online
                    onClicked: panel.service(live.online ? "stop" : "start")
                }
            }
            Divider {}
            Rectangle {
                visible: panel.dirty && s.available
                color: c.notice; Layout.fillWidth: true
                implicitHeight: pending.implicitHeight + 18
                RowLayout {
                    id: pending; anchors.fill: parent; anchors.margins: 9; anchors.leftMargin: 24; anchors.rightMargin: 24
                    enabled: !s.busy
                    Caption { text: t("Unapplied changes. Applying restarts the service and disconnects the current session.") }
                    ActionButton { text: t("Cancel"); onClicked: panel.discard() }
                    ActionButton { text: t("Apply"); primary: true; onClicked: panel.apply() }
                }
            }
            StackLayout {
                id: pages
                Layout.fillWidth: true; Layout.fillHeight: true
                Layout.minimumWidth: 0; Layout.minimumHeight: 0
                enabled: !s.busy
                currentIndex: s.loaded ? current : -1
                Dashboard {}
                Screens {}
                Profiles {}
                Sessions {}
                AudioPage {}
                Journal {}
                Host {}
                SettingsPage {}
            }
            Divider { visible: footerRow.visible }
            RowLayout {
                id: footerRow
                visible: !readiness.visible && Boolean(s.busy || s.message || !s.loaded)
                Layout.fillWidth: true; Layout.margins: 12; Layout.leftMargin: 22
                BusyIndicator { running: Boolean(s.busy || !s.loaded); visible: running; implicitWidth: 24; implicitHeight: 24 }
                Caption {
                    text: s.busy || s.message || t('Connecting to the service…')
                    maximumLineCount: 5; elide: Text.ElideRight
                }
                ActionButton { visible: !s.busy && s.loaded; text: t('Close'); onClicked: panel.dismiss() }
            }
        }
    }
    Dialog {
        id: question
        objectName: "confirmation"
        property string body
        property string action
        property bool danger
        property var callback
        anchors.centerIn: parent; width: Math.min(490, win.width - 50)
        modal: true; focus: true; closePolicy: Popup.CloseOnEscape
        onOpened: cancelButton.forceActiveFocus()
        contentItem: ColumnLayout {
            spacing: 20
            Caption { text: question.body }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { id: cancelButton; objectName: "cancelAction"; text: t("Cancel"); onClicked: question.reject() }
                ActionButton {
                    objectName: "confirmAction"; text: question.action; danger: question.danger; primary: !danger
                    onClicked: { question.accept(); question.callback() }
                }
            }
        }
    }
    AccessDialog { id: readiness }
    Dialog {
        id: mode
        objectName: "modeTrial"
        property int remaining
        property string label
        modal: true; focus: true; anchors.centerIn: parent
        title: t("Keep this display mode?")
        width: Math.min(480, win.width - 50); closePolicy: Popup.CloseOnEscape
        onRejected: panel.finishMode(false)
        onAccepted: panel.finishMode(true)
        Timer { running: mode.visible; repeat: true; interval: 1000; onTriggered: if (--mode.remaining <= 0) mode.reject() }
        contentItem: ColumnLayout {
            Caption { text: mode.label }
            Caption { text: t("Reverting automatically in {} s.").replace("{}", mode.remaining) }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                ActionButton { text: t("Revert"); onClicked: mode.reject() }
                ActionButton { text: t("Keep"); primary: true; onClicked: mode.accept() }
            }
        }
    }
}
