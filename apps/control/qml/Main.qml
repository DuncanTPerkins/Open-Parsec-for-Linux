import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppWindow {
    id: win
    dragHeight: headerRow.height
    translateLabel: win.t
    objectName: "OpenParsec"
    title: panel.access.permission ? "Parallax (!)" : "Parallax"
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
    readonly property bool setupPage: inWizard && routes[current] === "host" && !s.needsReview
    readonly property string phase: panel.access.phase
    readonly property bool portalStep: ["request","confirm","sharing"].includes(phase)
    readonly property string sharedFeatures: [t(s.remoteInput ? "Keyboard and mouse" : "View only"),
        s.sharedAudio ? t("Desktop audio") : "", s.sharedClipboard ? t("Clipboard") : ""].filter(Boolean).join("  ·  ")
    // Keep the monitor order when the user moves between setup and the dialog.
    property string mainKey: ""
    property string secondKey: ""
    function showAccess() {
        readiness.origin = win.activeFocusItem
        panel.check_host()
        readiness.open()
    }
    readonly property var routes: ["home","screens","profiles","sessions","audio","journal","host","settings","access","diagnostics"]
    readonly property var groups: ["home","stream","access","settings"]
    readonly property var titles: ["Home","Stream","Access","Settings"]
    readonly property var sections: [["home"],["screens","profiles","audio"],["access","sessions"],["settings","host","diagnostics","journal"]]
    readonly property var labels: ({screens:"Screens", profiles:"Profiles", audio:"Audio", access:"Permissions",
                                    sessions:"Sessions", settings:"General", host:"Hosting", diagnostics:"Diagnostics", journal:"Log"})
    readonly property int group: sections.findIndex(row => row.includes(routes[current]))
    readonly property color statusColor: ["idle","active"].includes(panel.access.badge) ? c.ok :
                                         panel.access.badge === "offline" ? c.dim : c.warn
    function interrupt(action, callback) {
        if (panel.access.count)
            confirm(action + "?", t("Connected clients will be disconnected."), action, true, callback)
        else callback()
    }
    function restart() { interrupt(t("Restart"), () => panel.service("restart")) }
    property int current: 0
    function t(text) { return panel.trText(text) }
    function navigate(key) {
        if (!routes.includes(key)) return
        current = routes.indexOf(key)
        panel.selected(key)
        Qt.callLater(function() {
            if (question.visible || readiness.visible || mode.visible || pages.currentIndex < 0) return
            const page = pages.itemAt(pages.currentIndex)
            if (page && page.focusFirst) page.focusFirst()
        })
    }
    function confirm(title, message, action, danger, callback) {
        question.origin = win.activeFocusItem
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
        function onRestartRequested() { win.restart() }
        function onQuitRequestedByUser() { win.interrupt(t("Quit"), () => panel.quitHost()) }
        function onStopRequested() { win.interrupt(t("Stop hosting"), () => panel.service("stop")) }
        function onSwitchRequested(mode) {
            win.confirm(t("Disable automatic startup?"),
                        t(s.standard ? "Disable hosting at login before switching to Enhanced." :
                          "Disable Enhanced hosting at boot before switching to Standard."),
                        t("Disable and switch"), true, () => panel.disableStartupAndSwitch(mode))
        }
        function onModeRequested(label) {
            mode.label = label; mode.remaining = 15; mode.open()
        }
    }
    RowLayout {
        anchors.fill: parent
        spacing: 0
        Rectangle {
            visible: s.available && !win.setupPage
            Layout.preferredWidth: compact ? 70 : 216
            Layout.fillHeight: true
            color: c.side
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 11
                spacing: 5
                RowLayout {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 44
                    Layout.leftMargin: compact ? 6 : 9
                    spacing: 11
                    Image { source: "../assets/openparsec.svg"; sourceSize: Qt.size(36,36) }
                    Caption { text: "Parallax"; heading: true; visible: !win.compact }
                }
                Repeater {
                    model: win.groups
                    ItemDelegate {
                        id: nav
                        required property int index
                        required property string modelData
                        objectName: "nav-" + modelData
                        Layout.fillWidth: true
                        Layout.preferredHeight: Math.max(win.height < 580 ? 36 : 43, implicitHeight)
                        highlighted: win.group === index
                        text: win.t(win.titles[index])
                        Accessible.name: text
                        display: compact ? AbstractButton.IconOnly : AbstractButton.TextBesideIcon
                        icon.source: "icons/" + ["home","screens","sessions","settings"][index] + ".svg"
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
                        onClicked: win.navigate(win.sections[index][0])
                    }
                }
                Item { Layout.fillHeight: true }
                Divider {}
                RowLayout {
                    Layout.leftMargin: compact ? 18 : 12
                    Layout.preferredHeight: 45
                    spacing: 10
                    Rectangle { implicitWidth: 10; implicitHeight: 10; radius: 5; color: win.statusColor }
                    Caption {
                        visible: !win.compact
                        text: panel.access.headline
                        compact: true
                    }
                }
            }
        }
        Rectangle { visible: s.available && !win.setupPage; implicitWidth: 1; Layout.fillHeight: true; color: c.line }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; Layout.minimumWidth: 0
            spacing: 0
            RowLayout {
                id: headerRow
                Layout.fillWidth: true
                Layout.leftMargin: compact ? 16 : 24
                Layout.rightMargin: win.integrated ? 12 : 24
                Layout.preferredHeight: 66
                spacing: 9
                Image { visible: !s.available || win.setupPage; source: "../assets/openparsec.svg"; sourceSize: Qt.size(38,38) }
                Caption {
                    text: s.available && !win.setupPage ? win.t(titles[win.group]) : win.t("Host setup")
                    font.pointSize: Qt.application.font.pointSize * 1.4; font.bold: true
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                }
                ToolButton {
                    objectName: "permissionWarning"
                    visible: s.available && panel.access.permission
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
                    objectName: "serviceButton"
                    visible: s.available && !s.needsReview && live.online
                    enabled: !s.busy
                    text: t("Stop hosting")
                    onClicked: win.interrupt(text, () => panel.service("stop"))
                }
                ToolButton {
                    objectName: "hostMenu"
                    visible: s.available
                    text: "•••"
                    Accessible.name: t("Host actions")
                    onClicked: actions.popup()
                    Menu {
                        id: actions
                        MenuItem {
                            visible: win.setupPage
                            height: visible ? implicitHeight : 0
                            text: t("Open Home")
                            onTriggered: win.navigate("home")
                        }
                        MenuItem { text: t("Restart"); enabled: live.online && !s.busy; onTriggered: win.restart() }
                        MenuItem {
                            visible: win.setupPage
                            height: visible ? implicitHeight : 0
                            text: t(s.standard ? "Switch to Enhanced" : "Switch to Standard")
                            enabled: !live.online && !s.busy
                            onTriggered: panel.chooseHosting(s.standard ? "enhanced" : "standard")
                        }
                        MenuItem { text: t("Diagnostics"); onTriggered: win.navigate("diagnostics") }
                        MenuItem {
                            objectName: "hideToTray"
                            enabled: s.trayAvailable && s.minimizeToTray && !s.busy
                            text: t("Hide to tray")
                            onTriggered: panel.hideToTray()
                        }
                    }
                }
                Rectangle {
                    visible: win.integrated && s.available
                    color: c.line
                    implicitWidth: 1; implicitHeight: 22
                    Layout.leftMargin: 2
                }
                WindowControls { frame: win }
            }
            Divider {}
            TabBar {
                id: tabs
                visible: s.available && !win.setupPage && win.group > 0
                Layout.fillWidth: true
                Layout.leftMargin: win.compact ? 16 : 26
                Layout.rightMargin: Layout.leftMargin
                background: Item {}
                currentIndex: win.sections[win.group].indexOf(win.routes[win.current])
                Repeater {
                    model: win.sections[win.group]
                    TabButton {
                        required property string modelData
                        id: tab
                        Accessible.name: text
                        objectName: "tab-" + modelData
                        implicitHeight: Math.max(42, contentItem.implicitHeight + 18)
                        font.bold: checked
                        palette.buttonText: checked ? c.text : c.dim
                        background: Rectangle {
                            color: tab.hovered ? c.hover : "transparent"
                            border.width: tab.visualFocus ? 2 : 0; border.color: c.accent
                            Rectangle {
                                anchors.bottom: parent.bottom; width: parent.width
                                height: tab.checked ? 3 : 1; color: tab.checked ? c.accent : c.line
                            }
                        }
                        text: win.t(win.labels[modelData] || "Home")
                        onClicked: win.navigate(modelData)
                    }
                }
            }
            Rectangle {
                visible: panel.dirty && s.available
                color: c.notice; Layout.fillWidth: true
                implicitHeight: pending.implicitHeight + 18
                RowLayout {
                    id: pending; anchors.fill: parent; anchors.margins: 9; anchors.leftMargin: 24; anchors.rightMargin: 24
                    enabled: !s.busy
                    Caption { text: t(panel.access.count ? "Applying changes restarts hosting." : "Unapplied changes") }
                    ActionButton { text: t("Cancel"); onClicked: panel.discard() }
                    ActionButton { objectName: "applyChanges"; text: t(s.needsReview ? "Review settings" : "Apply"); primary: true
                        onClicked: {
                            if (!s.needsReview) win.interrupt(text, () => panel.apply())
                            else if (win.routes[win.current] !== "access") win.navigate("access")
                            else win.confirm(t("Confirm access settings"), t("Check guest access, trusted accounts and sharing options below before hosting."),
                                             t("Apply"), false, () => panel.apply())
                        } }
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
                AccessPage {}
                Diagnostics {}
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
        property Item origin
        onClosed: if (origin && origin.visible && origin.enabled) origin.forceActiveFocus()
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
