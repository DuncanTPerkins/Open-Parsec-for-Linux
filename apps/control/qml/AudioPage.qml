import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Surface {
        Toggle {
            objectName: "selectAudio"
            text: t("Stream only selected applications")
            checked: config.audio_device === panel.monitorName()
            onToggled: panel.audioMode(checked)
        }
        Caption { text: t("Select apps while they are playing audio. You still hear them locally."); muted: true }
    }
    Surface {
        visible: config.audio_device === panel.monitorName()
        RowLayout {
            Caption { text: t("Applications"); heading: true }
            ActionButton { text: t("Refresh app list"); onClicked: panel.refresh_audio() }
        }
        Caption { visible: !panel.applications.length; text: t("No applications are playing audio."); muted: true }
        Repeater {
            model: panel.applications
            RowLayout {
                required property var modelData
                Caption { text: modelData.name + (modelData.playing ? "" : "  ·  " + t("Idle")) }
                Toggle {
                    Accessible.name: modelData.name
                    checked: modelData.chosen
                    onToggled: panel.toggleAudio(modelData.name,checked)
                }
            }
        }
    }
}
