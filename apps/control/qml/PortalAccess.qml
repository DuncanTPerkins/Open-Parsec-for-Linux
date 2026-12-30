import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: access
    Layout.fillWidth: true
    spacing: 10
    property bool wizard: false
    property bool dialog: false
    signal dismiss()
    readonly property var state: panel.status
    readonly property var session: panel.live
    readonly property bool multi: state.features.includes("portal-multi")
    readonly property bool picking: state.choices.length > 0
    readonly property bool ready: !panel.dirty && session.portal && !session.policyMismatch
    property string firstKey: ""
    property string secondKey: ""
    readonly property string main: state.choices.some(x => x.id === firstKey) ? firstKey :
                                   (picking ? state.choices[0].id : "")
    readonly property var others: [{id:"", label:t("Do not share")}].concat(state.choices.filter(x => x.id !== main))
    readonly property string second: others.some(x => x.id === secondKey) ? secondKey : ""
    function t(text) { return panel.trText(text) }
    function controlName(name) { return (dialog ? "access-" : wizard ? "wizard-" : "") + name }

    Caption {
        visible: !access.picking && !access.state.sharing
        text: access.dialog ? t("Choose the monitors to share in the desktop dialog.") :
              !access.state.features.includes("portal-capture") ? t("The host needs the ScreenCast portal and GStreamer PipeWire support.") :
              access.multi ? t("Choose monitors in the desktop dialog. If it allows several, confirm the main screen and an optional second screen here. Only the owner can view the second screen.") :
              t("This host can share one monitor. Update the native host for multiple monitors.")
        muted: true
    }
    GridLayout {
        visible: !access.picking && !access.state.sharing
        columns: width < 570 ? 1 : 2
        Layout.fillWidth: true
        columnSpacing: 20
        TickBox {
            id: remoteInput
            objectName: access.controlName("requestInput")
            visible: access.state.features.includes("portal-input")
            checked: win.shareOptions.input
            onToggled: win.setShareOption("input", checked)
            text: access.t("Allow keyboard and mouse")
        }
        TickBox {
            id: shareAudio
            objectName: access.controlName("shareAudio")
            checked: win.shareOptions.audio
            onToggled: win.setShareOption("audio", checked)
            text: access.t("Include desktop audio")
        }
        TickBox {
            id: remember
            objectName: access.controlName("rememberShare")
            visible: access.state.features.includes("portal-restore")
            checked: win.shareOptions.remember
            onToggled: win.setShareOption("remember", checked)
            text: access.t("Remember sharing permissions")
        }
        TickBox {
            id: clip
            objectName: access.controlName("shareClipboard")
            visible: remoteInput.visible && remoteInput.checked && access.state.features.includes("portal-clipboard")
            checked: win.shareOptions.clipboard
            onToggled: win.setShareOption("clipboard", checked)
            text: access.t("Sync text clipboard with owner")
        }
    }
    Caption {
        visible: shareAudio.visible && shareAudio.checked
        text: access.t("Includes all applications routed to the configured audio source.")
        compact: true; muted: true
    }
    Caption {
        visible: !access.picking && !access.state.sharing
        text: remember.visible && remember.checked ?
              access.t("If the desktop allows it, selected permissions stay active between connections and resume when hosting starts. Your desktop may ask again.") :
              access.t("Temporary sharing ends after disconnecting or waiting two minutes for a client.")
        compact: true; muted: true
    }
    Caption {
        visible: !access.picking && !access.state.sharing && !remoteInput.visible
        text: access.t("Keyboard and mouse access is unavailable. You can share in view-only mode.")
        color: look.colors.warn
    }
    ColumnLayout {
        visible: access.picking
        Layout.fillWidth: true
        Caption { heading: true; text: access.t("Confirm monitors") }
        Caption {
            text: access.t("Check the order before sharing. Sizes and coordinates are in desktop units. Unselected monitors stay private.")
            muted: true; compact: true
        }
        GridLayout {
            columns: width < 440 ? 1 : 2
            Layout.fillWidth: true
            Label { text: access.t("Main screen") }
            Choice {
                objectName: access.controlName("mainMonitor")
                Layout.fillWidth: true
                model: access.state.choices
                textRole: "label"
                currentIndex: access.state.choices.findIndex(x => x.id === access.main)
                onActivated: function(index) {
                    access.firstKey = model[index].id
                    if (access.secondKey === access.firstKey) access.secondKey = ""
                }
            }
            Label { visible: access.others.length > 1; text: access.t("Second screen") }
            Choice {
                objectName: access.controlName("secondMonitor")
                visible: access.others.length > 1
                Layout.fillWidth: true
                model: access.others
                textRole: "label"
                currentIndex: access.others.findIndex(x => x.id === access.second)
                onActivated: function(index) { access.secondKey = model[index].id }
            }
        }
        RowLayout {
            Layout.alignment: access.dialog ? Qt.AlignRight : Qt.AlignLeft
            ActionButton {
                objectName: access.controlName("confirmMonitors")
                primary: true
                text: access.t("Start sharing")
                enabled: access.ready && !!access.main
                onClicked: panel.selectScreens(access.main, access.second)
            }
            ActionButton { text: access.t("Cancel"); onClicked: panel.share(false, false, false) }
        }
    }
    RowLayout {
        visible: access.state.remembered
        Caption { text: access.t("Sharing permission saved"); muted: true }
        ActionButton { text: access.t("Stop and forget"); onClicked: panel.forgetShare() }
    }
    RowLayout {
        visible: !access.picking
        Caption {
            text: access.state.sharing ? access.t(access.state.remoteInput ? "Sharing with input" : "Sharing · view only") +
                  (access.state.sharedAudio ? "  ·  " + access.t("Audio") : "") +
                  (access.state.sharedClipboard ? "  ·  " + access.t("Clipboard") : "") :
                  remoteInput.checked && remoteInput.visible ? "" : access.t("View only")
        }
        ActionButton {
            visible: access.dialog
            text: access.t("Close")
            onClicked: access.dismiss()
        }
        ActionButton {
            objectName: access.controlName("portalShare")
            primary: !access.state.sharing
            enabled: access.state.sharing || (access.state.features.includes("portal-capture") && access.ready)
            text: access.t(access.state.sharing ? "Stop sharing" : access.dialog ? "Request access" : "Choose screens")
            onClicked: panel.share(!access.state.sharing, remoteInput.checked && remoteInput.visible,
                                   shareAudio.checked, remember.checked && remember.visible,
                                   clip.checked && clip.visible)
        }
    }
}
