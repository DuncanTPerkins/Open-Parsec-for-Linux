import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: dashboard
    readonly property var status: panel.access
    readonly property bool connected: status.count > 0
    readonly property bool portal: Boolean(panel.activeSettings.portal_capture)
    readonly property var primaryStats: [
        ["fps","Sent FPS",""], ["mbps","Video"," Mbit/s"], ["encode_ms","Encoding"," ms"],
        ["rtt","Round trip"," ms"], ["dropped_frames","Dropped frames",""]
    ]
    readonly property var moreStats: [
        ["fps2","Second screen"," FPS"], ["mbps2","Second screen"," Mbit/s"],
        ["capture_ms","Capture"," ms"], ["capture_to_bitstream_ms","Capture to encode"," ms"],
        ["decode_ms","Client decoding"," ms"], ["delivered_mbps","Delivered"," Mbit/s"],
        ["retransmits","Retransmits",""], ["packets_sent","Packets sent",""],
        ["congestion_events","Congestion events",""], ["audio_drops","Audio drops",""],
        ["audio_encode_ms","Audio encoding"," ms"], ["audio_mbps","Audio sent"," Mbit/s"],
        ["nvenc","GPU-wide NVENC"," %"], ["nvenc_ms","GPU-wide latency"," ms"], ["sessions","GPU-wide streams",""]
    ]
    function measured(row) { return live.stats[row[0]] !== undefined }
    function act() {
        switch (status.action) {
        case "start": panel.service("start"); break
        case "restart": win.restart(); break
        case "share":
            if (win.phase === "request" && s.remembered && panel.shareOptions.remember) panel.requestAccess()
            else win.showAccess()
            break
        default: win.navigate(status.action)
        }
    }
    Repeater {
        model: panel.pending
        Surface {
            id: request
            required property var modelData
            property int remaining: 0
            Timer {
                running: true; interval: 250; repeat: true; triggeredOnStart: true
                onTriggered: request.remaining = Math.max(0,Math.ceil((request.modelData.expires_ms - Date.now()) / 1000))
            }
            Caption { text: t("Connection request"); heading: true }
            Caption {
                text: (request.modelData.name || t("Remote client")) + "   ·   " +
                      t(request.modelData.owner ? "Owner" : "Guest") +
                      (request.modelData.account ? "   ·   #" + request.modelData.account : "")
            }
            RowLayout {
                Caption { text: t("Expires in {} s").replace("{}",request.remaining); muted: true }
                ActionButton {
                    text: t("Deny"); enabled: request.remaining > 0
                    onClicked: panel.decide(request.modelData.id, false)
                }
                ActionButton {
                    objectName: "acceptOnce"
                    text: t("Allow once"); enabled: request.remaining > 0
                    onClicked: panel.decide(request.modelData.id, true)
                }
            }
        }
    }
    Surface {
        RowLayout {
            ColumnLayout {
                Caption { text: live.hostname; muted: true }
                RowLayout {
                    Rectangle { implicitWidth: 10; implicitHeight: 10; radius: 5; color: win.statusColor }
                    Caption {
                        objectName: "readinessHeadline"
                        text: dashboard.status.headline
                        heading: true; font.pointSize: Qt.application.font.pointSize * 1.4
                    }
                }
            }
            ActionButton {
                objectName: "dashboardAccess"
                visible: !!dashboard.status.action && dashboard.status.action !== "home" && !dashboard.connected
                primary: !s.sharing && dashboard.status.badge !== "idle"
                text: t(({start:"Start hosting", restart:"Restart", diagnostics:"View connection details",
                    host:"Host setup", access:s.needsReview ? "Review settings" : "Manage access",
                    share:s.sharing ? "Manage access" : win.phase === "confirm" ? "Confirm monitors" :
                          s.remembered ? "Resume sharing" : "Choose screen"})[dashboard.status.action] || "Check access")
                onClicked: dashboard.act()
            }
        }
        Repeater {
            model: panel.guests.filter(g => g.connected)
            RowLayout {
                required property var modelData
                Caption { text: (dashboard.status.count > 1 ? (modelData.name || t("Remote client")) + " · " : "") + t(modelData.owner ? "Owner" : "Guest") }
                ActionButton { text: t("View session"); onClicked: win.navigate("sessions") }
                ActionButton { danger: true; text: t("Disconnect"); onClicked: panel.kick(modelData.id) }
            }
        }
        Caption {
            visible: live.signaling === "offline" && panel.events.length > 0
            text: panel.events.length ? panel.events[0].message : ""
            color: c.warn
        }
        RowLayout {
            visible: dashboard.portal || live.online
            Caption {
                muted: true
                text: dashboard.portal ?
                    [s.sharing ? win.sharedFeatures : t("No screens shared"), s.remembered ? t("Screen access saved") : ""].filter(Boolean).join("  ·  ") :
                    t("Clipboard: {}").replace("{}", live.clipboard && live.online ?
                    (live.guests.some(g => g.owner && g.connected) ? t("active with the owner") : t("ready")) : t("inactive"))
            }
            ActionButton { objectName: "homeStopSharing"; visible: s.sharing || s.waitingDisplays; text: t("Stop sharing"); onClicked: panel.stopShare() }
        }
    }
    Surface {
        visible: !!s.restoreFailure
        Caption { heading: true; text: t("Display mode was not restored"); color: c.warn }
        Caption { text: s.restoreFailure }
        ActionButton {
            visible: s.plasma
            text: t("Display Settings")
            onClicked: Qt.openUrlExternally("systemsettings://kcm_kscreen")
        }
        Caption { visible: !s.plasma; text: t("Open Display Settings and select the previous resolution."); muted: true }
    }
    Surface {
        visible: dashboard.connected
        RowLayout {
            Caption { text: t("Live performance"); heading: true }
            ActionButton {
                id: details; objectName: "streamDetails"; checkable: true
                text: t(checked ? "Hide details" : "Details")
            }
        }
        GridLayout {
            Layout.fillWidth: true; columns: width < 725 ? 3 : 5; columnSpacing: 15; rowSpacing: 12
            Repeater {
                model: dashboard.primaryStats.concat(details.checked ? dashboard.moreStats : []).filter(dashboard.measured)
                ColumnLayout {
                    required property var modelData
                    Layout.fillWidth: true; Layout.preferredWidth: 1
                    Caption { heading: true; text: live.stats[modelData[0]] + modelData[2] }
                    Caption { text: t(modelData[1]); muted: true; compact: true }
                }
            }
        }
        Caption {
            visible: !dashboard.primaryStats.some(dashboard.measured)
            text: t("Waiting for stream measurements…"); muted: true
        }
        Caption {
            visible: live.structured && dashboard.status.count > 1
            text: t("Totals across clients, with the slowest frame rate and highest latency.")
            muted: true; compact: true
        }
        Repeater {
            model: details.checked ? dashboard.primaryStats.concat(dashboard.moreStats).filter(row => live.percentiles[row[0]]) : []
            Caption {
                required property var modelData
                property var sample: live.percentiles[modelData[0]] || {}
                text: t(modelData[1]) + "   ·   " + t("Median") + " " + sample.median + " ms   ·   P95 " +
                      sample.p95 + " ms   ·   " + t("{} samples").replace("{}", sample.count)
                compact: true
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
                Caption {
                    visible: dashboard.connected
                    heading: true
                    text: stream.second && !live.feeds[0].secondary ? t("Not streamed") :
                          !stream.feed.width || !stream.feed.height ? t("Connecting…") :
                          [stream.feed.width + " × " + stream.feed.height, String(stream.feed.codec || "").toUpperCase(),
                           ({"nvenc":"NVENC","vaapi":"VA-API","software":t("Software"),"vulkan":"Vulkan"})[stream.feed.active_encoder]
                          ].filter(Boolean).join("   ·   ")
                }
                ColumnLayout {
                    Layout.fillWidth: true; visible: details.checked && dashboard.connected
                    Caption {
                        text: t("Target") + "   " + (stream.fps ? stream.fps + " FPS" : t("Native")) + "   ·   " +
                              (stream.second ? stream.applied.bitrate2 : stream.applied.bitrate) + " Mbit/s"
                    }
                    DisplayStatus { screen: stream.modelData }
                    Caption {
                        visible: !!text
                        text: stream.feed.transport_reason || stream.modelData.transport_reason || ""
                        muted: true; compact: true
                    }
                    Repeater {
                        model: [["capture_ms","Capture"],["source_ms","Source wait"],["transfer_ms","Transfer"],["convert_ms","Conversion"],
                                ["gpu_wait_ms","GPU wait"],["encode_ms","Encoding"],["collect_ms","Output collection"]]
                        Caption {
                            required property var modelData
                            property var value: (stream.feed.frame_timings || {})[modelData[0]] ??
                                                (stream.modelData.frame_timings || {})[modelData[0]]
                            visible: value !== undefined && value !== null
                            text: t(modelData[1]) + "   " + Number(value).toFixed(2) + " ms"
                            compact: true; muted: true
                        }
                    }
                }
            }
        }
    }
    Surface {
        visible: !s.sandbox && s.wifi === true && s.systemHelper
        Caption { text: t("Wi-Fi power saving detected"); heading: true }
        ActionButton { text: t("Turn off Wi-Fi power saving"); onClicked: panel.wifi(false) }
    }
}
