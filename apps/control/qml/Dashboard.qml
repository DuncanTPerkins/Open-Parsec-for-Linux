import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: dashboard
    function stat(key, unit) { return live.stats[key] === undefined ? "—" : live.stats[key] + unit }
    Surface {
        RowLayout {
            spacing: 16
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                Caption { text: live.hostname; heading: true; font.pointSize: Qt.application.font.pointSize * 1.4 }
                RowLayout {
                    Rectangle { implicitWidth: 9; implicitHeight: 9; radius: 5; color: live.online ? c.ok : c.dim }
                    Caption {
                        text: !live.online ? t("Service stopped or unreachable") :
                              live.guests.length ? t("Online  ·  {} session(s)").replace("{}",live.guests.length) : t("Online  ·  waiting for a client")
                    }
                }
                Caption {
                    text: t("Clipboard: {}").replace("{}", live.clipboard && live.online ?
                          (live.guests.some(g => g.owner && g.connected) ? t("active with the owner") : t("ready")) : t("inactive"))
                    muted: true
                }
            }
            ActionButton { text: t("Parsec client"); onClicked: panel.openClient() }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 14
        Repeater {
            model: panel.screens
            Surface {
                id: stream
                required property var modelData
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                property bool second: modelData.number === 1
                property var feed: live.feeds[modelData.number] || {}
                property var applied: panel.activeSettings
                property int fps: second ? applied.fps2 : applied.fps
                RowLayout {
                    Caption { heading: true; text: (stream.second ? t("Second screen") : t("Main screen")) + "  ·  " + stream.modelData.connector }
                    ActionButton { text: t("Screens"); onClicked: win.navigate("screens") }
                }
                Caption { text: stream.modelData.name + "   ·   " + stream.modelData.mode; muted: true }
                Divider {}
                Caption {
                    font.bold: true; font.pointSize: Qt.application.font.pointSize * 1.32
                    text: stream.second && !stream.applied.dual ? t("Streaming off") : !live.online ? t("Offline") :
                          stream.second && !live.feeds[0].secondary ? t("Not streamed") :
                          !live.guests.length || (stream.second && !live.guests.some(g => g.connected && g.owner)) ? t("Waiting") :
                          !stream.feed.width || !stream.feed.height || !stream.feed.fps || !stream.feed.codec ? t("Connecting…") :
                          stream.feed.width + " × " + stream.feed.height + "   " + stream.feed.fps + " FPS  " + String(stream.feed.codec).toUpperCase()
                }
                Caption {
                    text: (stream.fps || t("Native")) + (stream.fps ? " FPS" : "") + "   ·   " +
                          (stream.second ? stream.applied.bitrate2 : stream.applied.bitrate) + " Mbit/s   ·   " +
                          ((stream.second ? stream.applied.codec2 : stream.applied.codec) === "hevc" ? "HEVC" : "H.264")
                }
                Caption { text: t('Sent: {}').replace("{}", dashboard.stat(stream.second ? "mbps2":"mbps"," Mbit/s")); muted: true }
            }
        }
        Surface {
            visible: panel.screens.length === 0
            Caption { text: t("No connected displays.") }
            ActionButton { text: t("Reload screens"); onClicked: panel.refresh_screens() }
        }
    }
    Surface {
        Caption { heading: true; text: t("Live performance") }
        GridLayout {
            Layout.fillWidth: true; columns: width < 740 ? 3 : 5; columnSpacing: 15; rowSpacing: 18
            Repeater {
                model: [["nvenc","NVENC load"," %"],["encode_ms","Encoding"," ms"],["rtt","Network latency"," ms"],
                        ["nvenc_ms","Encoder latency"," ms"],["sessions","Encoded streams",""]]
                ColumnLayout {
                    required property var modelData
                    Layout.fillWidth: true; Layout.preferredWidth: 1
                    Caption { text: dashboard.stat(modelData[0],modelData[2]); heading: true; font.pointSize: Qt.application.font.pointSize * 1.42 }
                    Caption { text: t(modelData[1]); muted: true; compact: true }
                }
            }
        }
        Divider {}
        Caption { text: t("Updated every 2 seconds on the dashboard and in the tray during a stream."); muted: true; compact: true }
    }
    Surface {
        visible: !s.sandbox && s.wifi === true && s.systemHelper
        Caption { text: t("Wi-Fi power saving detected"); heading: true }
        ActionButton { text: t("Turn off Wi-Fi power saving"); onClicked: panel.wifi(false) }
    }
}
