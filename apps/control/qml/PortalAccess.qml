import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: access
    Layout.fillWidth: true
    spacing: 12
    property bool wizard: false
    property bool dialog: false
    signal dismiss()
    readonly property var state: panel.status
    readonly property var options: panel.shareOptions
    readonly property bool requesting: win.phase === "request"
    readonly property bool picking: win.phase === "confirm"
    readonly property bool canStop: state.sharing || state.waitingDisplays
    readonly property bool hasInput: state.features.includes("portal-input")
    readonly property bool canRemember: state.features.includes("portal-restore")
    readonly property string main: state.choices.some(x => x.id === win.mainKey) ? win.mainKey :
                                   (state.choices.length ? state.choices[0].id : "")
    readonly property var others: [{id:"", label:t("Do not share")}].concat(state.choices.filter(x => x.id !== main))
    readonly property string second: others.some(x => x.id === win.secondKey) ? win.secondKey : ""
    function t(text) { return panel.trText(text) }
    function controlName(name) { return (dialog ? "access-" : wizard ? "wizard-" : "") + name }

    Caption {
        visible: access.requesting
        text: access.state.remembered && access.options.remember ?
              t("Resume with your saved screens. To choose different screens, forget access first.") :
              access.state.features.includes("portal-multi") ? t("Choose one or two monitors in the desktop dialog.") :
              t("Choose one monitor in the desktop dialog.")
        muted: true
    }
    GridLayout {
        visible: access.requesting
        columns: width < 585 ? 1 : 2
        Layout.fillWidth: true
        columnSpacing: 20; rowSpacing: 4
        TickBox {
            objectName: access.controlName("requestInput")
            visible: access.hasInput
            Layout.fillWidth: true
            checked: access.options.input
            onToggled: panel.setShareOption("input", checked)
            text: access.t("Keyboard and mouse")
        }
        TickBox {
            objectName: access.controlName("shareAudio")
            Layout.fillWidth: true
            checked: access.options.audio
            onToggled: panel.setShareOption("audio", checked)
            text: access.t("Desktop audio")
        }
        TickBox {
            objectName: access.controlName("shareClipboard")
            visible: access.hasInput && access.state.features.includes("portal-clipboard")
            enabled: access.options.input
            Accessible.description: access.t("Clipboard sync requires keyboard and mouse access.")
            Layout.fillWidth: true
            checked: access.options.clipboard
            onToggled: panel.setShareOption("clipboard", checked)
            text: access.t("Sync clipboard text with owner")
        }
        TickBox {
            objectName: access.controlName("rememberShare")
            visible: access.canRemember
            Layout.fillWidth: true
            checked: access.options.remember
            onToggled: panel.setShareOption("remember", checked)
            text: access.t("Remember sharing permissions")
        }
    }
    Caption {
        visible: access.requesting
        text: (!access.hasInput ? access.t("Keyboard and mouse access is unavailable.") + " " :
              !access.options.input && access.state.features.includes("portal-clipboard") ?
              access.t("Clipboard sync requires keyboard and mouse access.") + " " : "") +
              (access.options.audio ? access.t(panel.activeSettings.audio_device === panel.monitorName() ? "Selected apps" : "Audio includes all apps on the selected output.") + " " : "") +
              (access.options.remember ? access.t("Allow the desktop to remember this choice. Sharing resumes when hosting starts.") :
               access.t("Sharing ends on disconnect or after two minutes without a client."))
        compact: true; muted: true
    }
    ColumnLayout {
        visible: access.picking
        Layout.fillWidth: true
        spacing: 12
        Caption {
            text: access.t("Only selected monitors are shared. Only the owner can see the second screen.")
            muted: true
        }
        GridLayout {
            columns: width < 440 ? 1 : 2
            Layout.fillWidth: true
            columnSpacing: 16; rowSpacing: 10
            Label { text: access.t("Main screen") }
            Choice {
                objectName: access.controlName("mainMonitor")
                Accessible.name: access.t("Main screen")
                Layout.fillWidth: true; Layout.minimumWidth: 0
                model: access.state.choices
                textRole: "label"
                currentIndex: access.state.choices.findIndex(x => x.id === access.main)
                onActivated: function(index) {
                    win.mainKey = model[index].id
                    if (win.secondKey === win.mainKey) win.secondKey = ""
                }
            }
            Label { visible: access.others.length > 1; text: access.t("Second screen") }
            Choice {
                objectName: access.controlName("secondMonitor")
                Accessible.name: access.t("Second screen")
                visible: access.others.length > 1
                Layout.fillWidth: true; Layout.minimumWidth: 0
                model: access.others
                textRole: "label"
                currentIndex: access.others.findIndex(x => x.id === access.second)
                onActivated: function(index) { win.secondKey = model[index].id }
            }
        }
    }
    Caption {
        visible: access.state.sharing
        text: win.sharedFeatures
    }
    RowLayout {
        visible: access.state.remembered && !access.picking
        Caption { text: access.t("Sharing permission saved"); muted: true }
        ActionButton {
            objectName: access.controlName("forgetShare")
            text: access.t("Forget access")
            onClicked: win.confirm(access.t("Forget access"),
                access.t("Stop sharing and remove the saved screen permission from Open Parsec?"),
                access.t("Forget access"), true, () => panel.forgetShare())
        }
    }
    RowLayout {
        Layout.fillWidth: true
        Caption {
            text: access.picking ? "" : access.state.sharing ? access.t("Stop sharing to change permissions.") :
                  access.options.input ? "" : access.t("View only")
            compact: true; muted: true
        }
        ActionButton {
            visible: access.dialog || access.picking
            text: access.t(access.picking ? "Cancel" : "Close")
            onClicked: access.picking ? panel.stopShare() : access.dismiss()
        }
        ActionButton {
            visible: access.picking
            objectName: access.controlName("confirmMonitors")
            primary: true
            text: access.t("Start sharing")
            enabled: !panel.dirty && !!access.main && panel.live.online && panel.live.portal
            onClicked: panel.selectScreens(access.main, access.second)
        }
        ActionButton {
            visible: !access.picking
            objectName: access.controlName("portalShare")
            primary: !access.canStop
            enabled: access.canStop || access.requesting
            text: access.t(access.canStop ? "Stop sharing" :
                           access.state.remembered && access.options.remember ? "Resume sharing" :
                           !panel.live.online ? "Start and share" : "Request access")
            onClicked: access.canStop ? panel.stopShare() : panel.requestAccess()
        }
    }
}
