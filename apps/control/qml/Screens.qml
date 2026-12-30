import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Surface {
        visible: s.features.includes("portal-capture") || Boolean(config.portal_capture)
        RowLayout {
            Caption { heading: true; text: t(win.phase === "confirm" ? "Confirm monitors" : s.standard ? "Screen sharing" : "Screen capture") }
            Toggle {
                objectName: "portalMode"; visible: !s.standard
                text: t("Use the desktop sharing dialog")
                checked: Boolean(config.portal_capture)
                enabled: checked || s.features.includes("portal-capture")
                onToggled: panel.change("portal_capture", checked)
            }
        }
        Caption {
            visible: !config.portal_capture
            text: t("Direct capture supports unattended access. The desktop dialog lets you consent to each share.")
            muted: true; compact: true
        }
        PortalAccess { visible: Boolean(config.portal_capture && win.portalStep) }
        RowLayout {
            visible: Boolean(config.portal_capture && !win.portalStep)
            Caption {
                text: panel.dirty ? t("Apply the new capture settings before sharing.") : panel.issues.join("\n")
                muted: true
            }
            ActionButton {
                visible: !panel.dirty
                text: t("Check access")
                onClicked: win.showAccess()
            }
        }
    }
    Surface {
        visible: !s.standard
        RowLayout {
            Caption { text: t("Connected displays"); heading: true }
            ActionButton { text: t("Reload screens"); onClicked: panel.refresh_screens() }
        }
        Caption { visible: !panel.monitors.length; text: t("No connected displays."); muted: true }
        Repeater {
            model: panel.monitors
            ColumnLayout {
                required property var modelData
                property var out: modelData
                Layout.fillWidth: true
                Divider {}
                RowLayout {
                    Caption { text: out.name + "   ·   " + (out.card ? out.card + ":" + out.drm : out.connector); font.bold: true }
                    Label { text: out.primary || out.desktop_primary ? t("Primary") : ""; color: c.dim }
                }
                Caption {
                    muted: true
                    text: (!out.enabled ? t("Disabled") : !out.card ? t("Desktop only") : out.current ?
                          out.current.width + " × " + out.current.height + "  ·  " + Math.round(out.current.refresh) + " Hz" : t("Active"))
                          + (out.hdr && out.enabled && out.card ? "   ·   " + t(panel.activeSettings.hdr_tonemap ? "HDR → SDR · Tone mapped" : "HDR → SDR stream") : "")
                }
            }
        }
    }
    Repeater {
        model: config.portal_capture ? (s.portalScreens.length ? s.portalScreens : s.features.includes("portal-video") ?
               [{number:0, connector:"PipeWire", configurable:false, choices:[], customs:[], modes:[]}] : []) : panel.screens
        Surface {
            id: editor
            required property var modelData
            property var screenData: modelData
            property bool second: screenData.number === 1
            property string fpsKey: second ? "fps2" : "fps"
            property string rateKey: second ? "bitrate2" : "bitrate"
            property string codecKey: second ? "codec2" : "codec"
            property int nativeHz: screenData.current ? Math.round(screenData.current.refresh) : 0
            RowLayout {
                Caption { text: t(editor.second ? "Second screen":"Main screen") + "  ·  " + editor.screenData.connector; heading: true }
                Toggle { visible: editor.second && !config.portal_capture; text: t("Stream this screen"); checked: config.dual; onToggled: panel.change("dual",checked) }
            }
            Caption {
                visible: Boolean(config.portal_capture && editor.screenData.mode)
                text: editor.screenData.mode || ""
                muted: true
            }
            FrameTransport {
                objectName: "screenTransport" + editor.screenData.number
                screenData: editor.screenData
            }
            Caption {
                visible: editor.screenData.configurable; muted: true; compact: true
                text: t("Applied right away on this PC, with 15 s to confirm. ★ = recommended mode.")
            }
            GridLayout {
                columns: 2; columnSpacing: 20; rowSpacing: 12
                Layout.fillWidth: true
                Label { visible: !config.portal_capture; text: t("Screen"); Layout.preferredWidth: 154 }
                Choice {
                    visible: !config.portal_capture; Layout.fillWidth: true
                    model: editor.screenData.choices.map(x => x || t("Automatic") + "  ·  " + editor.screenData.drm)
                    currentIndex: editor.screenData.choices.indexOf(editor.screenData.selected)
                    onActivated: panel.change(editor.second ? "output2" : "output", editor.screenData.choices[currentIndex])
                }
                Label { visible: editor.screenData.configurable; text: t("Screen mode") }
                RowLayout {
                    visible: editor.screenData.configurable
                    Choice {
                        id: modes; Layout.fillWidth: true
                        model: editor.screenData.modes
                        textRole: "label"; valueRole: "id"
                        currentIndex: editor.screenData.modes.findIndex(m => m.current)
                    }
                    ActionButton {
                        text: t("Switch mode"); enabled: modes.currentIndex >= 0
                        onClicked: panel.tryMode(editor.screenData.connector, modes.currentValue)
                    }
                }
                Label { text: t("Stream FPS") }
                RowLayout {
                    TickBox {
                        text: editor.nativeHz ? t("Native ({} Hz)").replace("{}",editor.nativeHz) : t("Native")
                        checked: config[editor.fpsKey] === 0
                        onToggled: panel.change(editor.fpsKey, checked ? 0 : customFps.value)
                    }
                    NumberBox {
                        id: customFps; objectName: editor.fpsKey; Layout.fillWidth: true; from: 15; to: 240
                        enabled: config[editor.fpsKey] !== 0
                        value: config[editor.fpsKey] || editor.nativeHz || 60
                        onValueModified: panel.change(editor.fpsKey, value)
                    }
                }
                Label { text: t("Max bitrate (Mbit/s)") }
                RowLayout {
                    NumberBox {
                        objectName: editor.rateKey
                        Layout.fillWidth: true
                        value: config[editor.rateKey]
                        onValueModified: panel.change(editor.rateKey,value)
                    }
                    Repeater {
                        model: [10,20,50,100]
                        ActionButton {
                            required property int modelData
                            text: modelData; leftPadding: 10; rightPadding: 10
                            onClicked: panel.change(editor.rateKey, modelData)
                        }
                    }
                }
                Label { text: t("Codec") }
                Choice {
                    Layout.fillWidth: true
                    model: [t("H.264  (most compatible)"),t("HEVC / H.265  (better picture at the same bitrate)")]
                    enabled: config.encoder !== "software"
                    currentIndex: enabled && config[editor.codecKey] === "hevc" ? 1 : 0
                    onActivated: panel.change(editor.codecKey, currentIndex ? "hevc" : "h264")
                }
            }
            Caption {
                color: config[editor.rateKey] > 100 ? c.warn : c.dim; compact: true
                text: config[editor.rateKey] > 100 ? t("Very high: the stream can stutter, freeze or become unusable, even on a fast network. Lower it if that happens.") :
                      t("Suggested: 10 over the internet, 20 for desktop work, 50 for games, 100 on a cable. Any value works.")
            }
            Caption {
                compact: true; muted: true
                text: t("Stream FPS is capped at the screen refresh rate. HEVC falls back to H.264 for incompatible clients.")
            }
            ColumnLayout {
                visible: editor.screenData.configurable && !s.sandbox
                Layout.fillWidth: true; spacing: 10
                Divider {}
                Caption { text: t("Custom resolutions"); heading: true }
                Repeater {
                    model: editor.screenData.customs
                    RowLayout {
                        required property var modelData
                        Caption { text: modelData.spec + (modelData.active ? "" : "   ·   " + t("Not active since the last restart")) }
                        ActionButton {
                            text: t("Remove"); danger: true
                            onClicked: panel.customMode(editor.screenData.connector, editor.screenData.drm, "remove", modelData.spec)
                        }
                    }
                }
                ActionButton {
                    visible: editor.screenData.customs.some(m => !m.active)
                    text: t("Restore my custom resolutions")
                    onClicked: panel.customMode(editor.screenData.connector, editor.screenData.drm,"restore","")
                }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Label { text: t("Width"); height: 34; verticalAlignment: Text.AlignVCenter }
                    NumberBox { id: cw; from: 640; to: 4095; value: editor.screenData.current ? editor.screenData.current.width : 1920 }
                    Label { text: t("Height"); height: 34; verticalAlignment: Text.AlignVCenter }
                    NumberBox { id: ch; from: 480; to: 4095; value: editor.screenData.current ? editor.screenData.current.height : 1080 }
                    Label { text: "Hz"; height: 34; verticalAlignment: Text.AlignVCenter }
                    NumberBox { id: hz; from: 24; to: 240; value: editor.nativeHz || 60 }
                    ActionButton {
                        text: t("Add and try")
                        onClicked: panel.customMode(editor.screenData.connector,editor.screenData.drm,"add",
                                                  (cw.value - cw.value % 8) + "x" + ch.value + "@" + hz.value)
                    }
                }
            }
        }
    }
}
