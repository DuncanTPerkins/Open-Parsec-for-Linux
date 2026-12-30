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
    // The wizard, Screens and the access dialog edit the same pending request.
    // Save it only when the user actually asks the desktop for access.
    readonly property bool inWizard: s.sandbox && s.available && ["login","start","verify"].includes(s.step)
    property var shareDraft: ({})
    readonly property var shareOptions: Object.assign({input: inWizard, remember: inWizard, audio: false, clipboard: false},
                                                      s.requested, shareDraft)
    function setShareOption(key, value) {
        let draft = Object.assign({}, shareDraft)
        draft[key] = value
        shareDraft = draft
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
                    Rectangle { implicitWidth: 10; implicitHeight: 10; radius: 5; color: live.online ? c.ok : c.dim }
                    Caption {
                        visible: !win.compact
                        text: live.online ? t("Online") : t("Offline")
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
                    visible: panel.issues.length > 0
                    text: "!"
                    font.bold: true
                    font.pixelSize: 19
                    implicitWidth: 34; implicitHeight: 34
                    Accessible.name: win.t("Check streaming access") + ". " + panel.issues.join(" ")
                    ToolTip.visible: hovered || visualFocus
                    ToolTip.text: panel.issues.join("\n")
                    background: Rectangle {
                        radius: 17
                        color: parent.hovered ? c.hover : c.inset
                        border.width: parent.visualFocus ? 3 : 2
                        border.color: c.warn
                    }
                    onClicked: {
                        panel.check_host()
                        readiness.open()
                    }
                }
                ActionButton {
                    objectName: "hideToTray"
                    visible: s.available && s.trayAvailable && s.minimizeToTray
                    enabled: !s.busy
                    text: t("Hide to tray")
                    onClicked: panel.hideToTray()
                }
                ActionButton {
                    visible: s.available
                    enabled: !s.busy && live.online
                    text: t("Restart")
                    onClicked: panel.service("restart")
                }
                ActionButton {
                    objectName: "serviceButton"
                    visible: s.available; enabled: !s.busy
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
                visible: Boolean(s.busy || s.message || !s.loaded)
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
    Dialog {
        id: readiness
        objectName: "accessDetails"
        title: t("Streaming access")
        modal: true; focus: true; anchors.centerIn: parent
        width: Math.min(550, win.width - 50)
        readonly property bool needsLogin: s.step === "login" ||
            (!live.online && (s.health.signed_in === false || s.health.sealed === false))
        readonly property bool canShare: Boolean(s.available && !needsLogin && panel.activeSettings.portal_capture &&
            live.online && live.portal && !live.policyMismatch && !panel.dirty &&
            s.features.includes("portal-capture") && s.health.portal !== false)
        readonly property bool sharing: s.sharing
        readonly property string progress: s.busy
        property bool attempted: false
        onProgressChanged: if (visible && progress) attempted = true
        onCanShareChanged: if (canShare) attempted = false
        onClosed: attempted = false
        onSharingChanged: if (sharing && opened && !panel.issues.length) close()
        contentItem: ColumnLayout {
            spacing: 12
            Caption {
                visible: !readiness.canShare || s.sharing
                text: panel.issues.length ? panel.issues.join("\n") : win.t("Ready to stream")
            }
            Caption {
                objectName: "accessFeedback"
                visible: Boolean(readiness.progress || (readiness.attempted && s.message))
                text: readiness.progress || s.message
                maximumLineCount: 4; elide: Text.ElideRight
                color: readiness.progress ? c.text : c.warn
            }
            PortalAccess {
                visible: readiness.canShare
                enabled: !s.busy
                dialog: true
                onDismiss: readiness.close()
            }
            Caption {
                visible: panel.dirty
                text: win.t("Apply or discard your changes first.")
            }
            RowLayout {
                visible: !readiness.canShare
                Layout.alignment: Qt.AlignRight
                ActionButton { text: win.t("Close"); onClicked: readiness.close() }
                ActionButton {
                    objectName: "accessPrerequisite"
                    visible: s.available && !panel.dirty && (win.inWizard || !s.step) &&
                             (readiness.needsLogin || !live.online)
                    enabled: !s.busy
                    text: win.t(readiness.needsLogin ? "Sign in" : "Start host")
                    primary: true
                    onClicked: {
                        if (readiness.needsLogin) {
                            readiness.close()
                            panel.login(win.inWizard)
                        } else panel.service("start")
                    }
                }
                ActionButton {
                    visible: win.routes[win.current] !== "host" && !panel.dirty
                    text: win.t("Host setup")
                    onClicked: { readiness.close(); win.navigate("host") }
                }
            }
        }
    }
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
