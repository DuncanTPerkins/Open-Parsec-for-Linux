import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: audioPage
    readonly property bool permitted: !panel.activeSettings.portal_capture || (s.sharing && s.sharedAudio)
    readonly property bool routed: panel.activeSettings.audio_device === panel.monitorName()
    Surface {
        Caption {
            heading: true
            text: t(!audioPage.permitted || !live.online ? "Audio sharing off" :
                    audioPage.routed ? "Selected apps" : "All desktop audio")
        }
        Caption {
            visible: !audioPage.permitted
            text: t("Enable desktop audio in Access. Changing permissions stops the current share.")
            muted: true
        }
        ActionButton {
            visible: !audioPage.permitted
            text: t("Manage access")
            onClicked: win.navigate("access")
        }
    }
    Surface {
        visible: !s.standard && config.audio_backend !== undefined
        RowLayout {
            Caption { text: t("Desktop audio"); heading: true }
            Choice {
                Accessible.name: t("Desktop audio")
                property var codes: ["auto", "pulse", "pipewire"]
                model: [t("Automatic"), "PulseAudio", "PipeWire"]
                enabled: !config.audio_device
                Layout.preferredWidth: 225
                currentIndex: Math.max(0,codes.indexOf(config.audio_backend))
                onActivated: panel.change("audio_backend",codes[currentIndex])
            }
        }
        Caption {
            text: config.audio_device ? t("Selected applications use the PulseAudio mixer.") :
                  s.features.includes("native-audio") ? t("PipeWire records the default output. Automatic prefers the PulseAudio mixer when available.") :
                  t("Native PipeWire capture requires pw-cat and WirePlumber’s wpctl on the host.")
            muted: true; compact: true
        }
    }
    Surface {
        Toggle {
            objectName: "selectAudio"
            text: t("Stream only selected applications")
            enabled: checked || (audioPage.permitted && (s.backends.audio === undefined || s.features.includes("app-audio")))
            checked: config.audio_device === panel.monitorName()
            onToggled: panel.audioMode(checked)
        }
        Caption {
            visible: s.backends.audio !== undefined && !s.features.includes("app-audio")
            text: t("Application audio needs a running PulseAudio or PipeWire Pulse server and pactl.")
            muted: true
        }
        Caption { text: t("Select apps while they are playing audio. You still hear them locally."); muted: true }
    }
    Surface {
        visible: config.audio_device === panel.monitorName()
        RowLayout {
            Caption { text: t("Applications"); heading: true }
            ActionButton { text: t("Refresh app list"); onClicked: panel.refresh_audio() }
        }
        Caption {
            visible: !audioPage.routed
            text: t("Apply audio changes before selecting applications."); muted: true
        }
        Caption { visible: !panel.applications.length; text: t("No applications are playing audio."); muted: true }
        Repeater {
            model: panel.applications
            RowLayout {
                required property var modelData
                Caption { text: modelData.name + (modelData.playing ? "" : "  ·  " + t("Idle")) }
                Toggle {
                    enabled: audioPage.permitted && live.online && audioPage.routed
                    Accessible.name: modelData.name
                    checked: modelData.chosen
                    onToggled: panel.toggleAudio(modelData.name,checked)
                }
            }
        }
    }
}
