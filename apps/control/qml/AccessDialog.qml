import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Dialog {
    id: accessWindow
    objectName: "accessDetails"
    modal: true; focus: true; anchors.centerIn: parent
    Overlay.modal: Rectangle { color: "#66000000" }
    width: Math.min(540, win.width - 48)
    height: Math.min(implicitHeight, win.height - 36)
    padding: 20; topPadding: 16
    title: win.t(win.phase === "confirm" ? "Confirm monitors" : "Streaming access")
    readonly property string progress: win.s.busy
    readonly property bool sharing: win.s.sharing
    property bool attempted: false
    onProgressChanged: if (visible && progress) attempted = true
    property Item origin
    onClosed: {
        attempted = false
        if (origin && origin.enabled && origin.visible) origin.forceActiveFocus()
    }
    onSharingChanged: if (sharing && opened) close()
    background: Rectangle { radius: 12; color: win.c.card; border.color: win.c.line }
    header: Label {
        text: accessWindow.title
        font.bold: true; font.pointSize: Qt.application.font.pointSize * 1.25
        leftPadding: 20; topPadding: 19
    }
    contentItem: ScrollView {
        id: scroll
        contentWidth: availableWidth
        implicitHeight: body.implicitHeight
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        ColumnLayout {
            id: body
            width: scroll.availableWidth
            spacing: 14
            Caption {
                visible: !win.portalStep || (accessWindow.sharing && panel.issues.length > 0)
                text: panel.issues.length ? panel.issues.join("\n") : win.t("Ready to stream")
            }
            RowLayout {
                visible: Boolean(accessWindow.progress || (accessWindow.attempted && win.s.message))
                BusyIndicator { visible: running; running: !!accessWindow.progress; implicitWidth: 22; implicitHeight: 22 }
                Caption {
                    objectName: "accessFeedback"
                    text: accessWindow.progress || win.s.message
                    color: accessWindow.progress ? win.c.text : win.c.warn
                    maximumLineCount: 4; elide: Text.ElideRight
                }
            }
            PortalAccess {
                visible: win.portalStep
                enabled: !accessWindow.progress
                dialog: true
                onDismiss: accessWindow.close()
            }
            RowLayout {
                visible: !win.portalStep
                Layout.alignment: Qt.AlignRight
                ActionButton { text: win.t("Close"); onClicked: accessWindow.close() }
                ActionButton {
                    objectName: "accessPrerequisite"
                    visible: !panel.dirty && (["login","start","restart","unavailable"].includes(win.phase) ||
                             (win.routes[win.current] !== "host" && win.s.available))
                    enabled: !accessWindow.progress && !win.s.checking
                    text: win.t(win.phase === "login" ? "Sign in" : win.phase === "start" ? "Start host" :
                                win.phase === "restart" ? "Restart" : win.phase === "unavailable" ? "Check again" : "Host setup")
                    primary: true
                    onClicked: {
                        if (win.phase === "unavailable") { panel.check_host(); return }
                        accessWindow.close()
                        if (win.phase === "login") panel.login(win.inWizard)
                        else if (win.phase === "start") panel.service("start")
                        else if (win.phase === "restart") win.restart()
                        else win.navigate("host")
                    }
                }
            }
        }
    }
}
