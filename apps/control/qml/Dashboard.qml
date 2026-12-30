import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: dashboard
    function stat(key, unit) { return live.stats[key] === undefined ? "—" : live.stats[key] + unit }
    readonly property bool portal: Boolean(panel.activeSettings.portal_capture)
    readonly property bool connected: live.guests.some(g => g.connected)
    readonly property bool ready: live.online && !s.restoring && panel.issues.length === 0
    Surface {
        RowLayout {
            spacing: 16
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                Caption { text: live.hostname; heading: true; font.pointSize: Qt.application.font.pointSize * 1.4 }
                RowLayout {
                    Rectangle {
                        implicitWidth: 9; implicitHeight: 9; radius: 5
                        color: !live.online ? c.dim : dashboard.ready ? c.ok : c.warn
                    }
                    Caption {
                        text: !live.online ? t("Host stopped") :
                              live.signaling === "offline" ? t("Host running · Parsec offline") :
                              live.signaling === "connecting" ? t("Connecting to Parsec…") :
                              dashboard.connected ? t("Online  ·  {} session(s)").replace("{}",live.guests.length) :
                              dashboard.ready ? t("Ready to stream") : t("Host running")
                    }
                }
                Caption {
                    visible: !dashboard.portal
                    text: t("Clipboard: {}").replace("{}", live.clipboard && live.online ?
                          (live.guests.some(g => g.owner && g.connected) ? t("active with the owner") : t("ready")) : t("inactive"))
                    muted: true
                }
            }
            ActionButton { text: t("Parsec client"); onClicked: panel.openClient() }
        }
        Divider { visible: dashboard.portal || live.policyMismatch }
        RowLayout {
            visible: dashboard.portal || live.policyMismatch
            spacing: 10
            Caption {
                text: s.restoring ? t("Restoring screen access…") : s.sharing ? win.sharedFeatures :
                      win.phase === "request" && s.remembered ? t("Screen sharing paused") :
                      win.phase === "request" ? t("No screens shared") :
                      panel.issues.join("\n")
                muted: s.sharing
            }
            ActionButton {
                objectName: "dashboardAccess"
                visible: !s.restoring
                primary: !s.sharing
                text: t(s.sharing ? "Manage access" : win.phase === "request" && s.remembered ? "Resume sharing" :
                        win.phase === "confirm" ? "Confirm monitors" :
                        win.phase === "request" ? "Set up sharing" : "Check access")
                onClicked: win.phase === "request" && s.remembered && panel.shareOptions.remember ?
                           panel.requestAccess() : win.showAccess()
            }
            ActionButton {
                visible: s.sharing
                text: t("Stop sharing")
                onClicked: panel.stopShare()
            }
        }
    }
    GridLayout {
        visible: !dashboard.portal || s.sharing
        Layout.fillWidth: true
        columns: width < 680 ? 1 : 2
        columnSpacing: 14; rowSpacing: 14
        Repeater {
            model: panel.activeSettings.portal_capture ?
                   s.portalScreens.length ? s.portalScreens : [{number:0, connector:"PipeWire", name:t("Shared screen"), mode:s.source ? s.source + "  ·  SDR" : t("Waiting for a screen")}] : panel.screens
            Surface {
                id: stream
                required property var modelData
                Layout.fillHeight: true
                Layout.preferredWidth: 1
                property bool second: modelData.number === 1
                property var feed: live.feeds[modelData.number] || {}
                property var applied: panel.activeSettings
                property int fps: second ? applied.fps2 : applied.fps
                Caption { heading: true; text: (stream.second ? t("Second screen") : t("Main screen")) + "  ·  " + stream.modelData.connector }
                Caption { text: (dashboard.portal ? "" : stream.modelData.name + "   ·   ") + stream.modelData.mode; muted: true }
                FrameTransport {
                    objectName: "dashboardTransport" + stream.modelData.number
                    screenData: stream.modelData
                }
                Divider {}
                Caption {
                    visible: !dashboard.portal || live.guests.length > 0
                    font.bold: true; font.pointSize: Qt.application.font.pointSize * 1.32
                    text: stream.second && !stream.applied.portal_capture && !stream.applied.dual ? t("Streaming off") : !live.online ? t("Offline") :
                          stream.second && !live.feeds[0].secondary ? t("Not streamed") :
                          !live.guests.length || (stream.second && !live.guests.some(g => g.connected && g.owner)) ? t("Waiting") :
                          !stream.feed.width || !stream.feed.height || !stream.feed.fps || !stream.feed.codec ? t("Connecting…") :
                          stream.feed.width + " × " + stream.feed.height + "   " + stream.feed.fps + " FPS  " + String(stream.feed.codec).toUpperCase()
                }
                Caption {
                    text: (stream.fps || t("Native")) + (stream.fps ? " FPS" : "") + "   ·   " +
                          (stream.second ? stream.applied.bitrate2 : stream.applied.bitrate) + " Mbit/s   ·   " +
                          (stream.applied.encoder !== "software" && (stream.second ? stream.applied.codec2 : stream.applied.codec) === "hevc" ? "HEVC" : "H.264")
                }
                Caption {
                    visible: live.stats[stream.second ? "mbps2" : "mbps"] !== undefined
                    text: t('Sent: {}').replace("{}", dashboard.stat(stream.second ? "mbps2":"mbps"," Mbit/s"))
                    muted: true
                }
            }
        }
        Surface {
            visible: !panel.activeSettings.portal_capture && panel.screens.length === 0
            Caption { text: t("No connected displays.") }
            ActionButton { text: t("Reload screens"); onClicked: panel.refresh_screens() }
        }
    }
    Surface {
        visible: dashboard.connected || (!dashboard.portal && Object.keys(live.stats).length > 0)
        Caption { heading: true; text: t("Live performance") }
        GridLayout {
            Layout.fillWidth: true; columns: width < 740 ? 3 : 5; columnSpacing: 15; rowSpacing: 18
            Repeater {
                model: [["nvenc","NVENC load"," %"],["encode_ms","Encoding"," ms"],["rtt","Network latency"," ms"],
                        ["nvenc_ms","Encoder latency"," ms"],["sessions","Encoded streams",""]].concat(live.structured ? [
                        ["fps","Sent FPS",""],["capture_ms","Capture"," ms"],["decode_ms","Client decoding"," ms"],
                        ["retransmits","Retransmits",""],["dropped_frames","Dropped frames",""],
                        ["audio_drops","Audio drops",""],["audio_encode_ms","Audio encoding"," ms"],
                        ["audio_mbps","Audio sent"," Mbit/s"],["delivered_mbps","Delivered"," Mbit/s"],
                        ["packets_sent","Packets sent",""],["capture_to_bitstream_ms","Capture to encode"," ms"],
                        ["congestion_events","Congestion events",""]] : [])
                ColumnLayout {
                    required property var modelData
                    Layout.fillWidth: true; Layout.preferredWidth: 1
                    Caption { text: dashboard.stat(modelData[0],modelData[2]); heading: true; font.pointSize: Qt.application.font.pointSize * 1.42 }
                    Caption { text: t(modelData[1]); muted: true; compact: true }
                }
            }
        }
        Caption {
            visible: live.structured && live.guests.length > 1
            text: t("Totals across clients, with the slowest frame rate and highest latency.")
            muted: true; compact: true
        }
    }
    Surface {
        visible: !s.sandbox && s.wifi === true && s.systemHelper
        Caption { text: t("Wi-Fi power saving detected"); heading: true }
        ActionButton { text: t("Turn off Wi-Fi power saving"); onClicked: panel.wifi(false) }
    }
}
