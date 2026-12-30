import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    property var info: s.health
    property bool missing: info.kind === "missing"
    Caption { text: panel.access.headline; heading: true }
    Surface {
        visible: !!info.kind && !missing && info.kind !== "legacy"
        RowLayout {
            Caption { text: t("System check"); heading: true }
            BusyIndicator { visible: !!s.checking; running: visible; implicitWidth: 26; implicitHeight: 26 }
            ActionButton { text: t("Check again"); enabled: !s.checking; onClicked: panel.check_host() }
        }
        Repeater {
            model: s.checks
            RowLayout {
                required property var modelData
                spacing: 12
                Rectangle {
                    implicitHeight: 9; implicitWidth: 9; radius: 5
                    color: modelData.state === "idle" ? c.dim : modelData.state === "ok" ? c.ok : c.warn
                }
                Caption { text: modelData.title }
                Caption {
                    text: modelData.value; horizontalAlignment: Text.AlignRight
                    color: modelData.state === "warn" ? c.warn : c.text
                }
            }
        }
        RowLayout {
            visible: live.online && !!live.signaling
            Caption { text: t("Parsec connection") }
            Label {
                text: t(live.signaling === "online" ? "Connected" : live.signaling === "connecting" ? "Connecting…" : "Offline")
                color: live.signaling === "online" ? c.ok : c.warn
            }
        }
        Caption { text: t("Connect from another device to test remote access."); muted: true; compact: true }
        VideoTest { visible: !!info.companion && s.available && !s.standard }
        ActionButton { visible: !!info.companion && s.available && !live.online && !win.inWizard; text: t("Sign in"); onClicked: panel.login(true) }
    }
    Surface {
        visible: s.available && !win.inWizard && s.api !== ""
        RowLayout {
            Caption { text: t(s.standard ? "Flatpak" : "Desktop agent"); heading: true }
            Label { text: s.hostVersion + "   ·   API " + s.api; color: c.dim }
        }
        Repeater {
            model: [["Displays","display"],["Capture","capture"],["Audio","audio"],["Remote input","input"],
                    ["Video hardware","encoders"],["Colour","color"],["Protocol","protocol"]]
            RowLayout {
                required property var modelData
                visible: Boolean(s.backends[modelData[1]])
                Caption { text: t(modelData[0]); muted: true }
                Caption { text: (s.backends[modelData[1]] || "").replace(",", ", "); horizontalAlignment: Text.AlignRight }
            }
        }
        Caption {
            visible: s.api === "1.0"
            text: t("This host supports basic controls. Update the host to enable approval and detailed connection diagnostics.")
            muted: true
        }
    }
    ActionButton { text: t("Open log"); onClicked: win.navigate("journal") }
    Surface {
        visible: panel.events.length > 0
        RowLayout {
            Caption { text: t("Recent connection events"); heading: true }
            ActionButton { text: t("Clear history"); onClicked: panel.clearHistory() }
        }
        Repeater {
            model: panel.events
            ColumnLayout {
                required property var modelData
                Layout.fillWidth: true
                Caption {
                    text: new Date(modelData.timestamp_ms).toLocaleString(Qt.locale(), Locale.ShortFormat) +
                          "   ·   " + modelData.stage + (modelData.attempt ? "   ·   #" + modelData.attempt : "")
                    muted: true; compact: true
                }
                Caption { text: modelData.message + (modelData.code ? " (" + modelData.code + ")" : "") }
            }
        }
    }
}
