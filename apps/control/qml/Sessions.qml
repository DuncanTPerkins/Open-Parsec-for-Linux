import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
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
        visible: !panel.guests.length && !panel.pending.length
        Caption { text: t("No client connected."); heading: true }
        Caption { text: t("Connected clients and their input permissions will appear here."); muted: true }
    }
    Repeater {
        model: panel.guests
        Surface {
            id: guest
            required property var modelData
            RowLayout {
                ColumnLayout {
                    Caption { text: guest.modelData.name || t("Remote client"); heading: true }
                    Caption {
                        text: t(guest.modelData.owner ? "Owner" : "Guest") + "   ·   " +
                            t(guest.modelData.connected ? "connected" : "connecting…")
                        muted: true
                    }
                }
                ActionButton { danger: true; text: t("Disconnect"); onClicked: panel.kick(guest.modelData.id) }
            }
            RowLayout {
                visible: Boolean(guest.modelData.connected && guest.modelData.account && s.features.includes("approval"))
                Caption { text: t("Account #{}").replace("{}",guest.modelData.account || ""); muted: true }
                ActionButton {
                    visible: !(config.trusted_users || []).includes(guest.modelData.account)
                    text: t("Trust account")
                    onClicked: {
                        const account = guest.modelData.account
                        win.confirm(t("Trust this account?"),
                            t("All devices signed into account #{} will skip approval after you apply settings. Guest limits still apply.").replace("{}",account),
                            t("Trust account"), false, () => panel.trustAccount(account,true))
                    }
                }
            }
            RowLayout {
                visible: Boolean(guest.modelData.perms)
                Repeater {
                    model: ["Keyboard","Mouse","Gamepad"]
                    TickBox {
                        required property string modelData
                        text: t(modelData)
                        checked: Boolean((guest.modelData.perms || {})[modelData.toLowerCase()])
                        onToggled: panel.permission(guest.modelData.id, modelData.toLowerCase(), checked)
                    }
                }
            }
        }
    }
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
