import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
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
            Caption { visible: live.portal && !s.remoteInput; text: t("View only"); muted: true }
            RowLayout {
                visible: Boolean(guest.modelData.perms) && (!live.portal || s.remoteInput)
                Repeater {
                    model: live.portal ? ["Keyboard","Mouse"] : ["Keyboard","Mouse","Gamepad"]
                    TickBox {
                        required property string modelData
                        text: t(modelData)
                        Accessible.name: text + " · " + (guest.modelData.name || t("Remote client"))
                        checked: Boolean((guest.modelData.perms || {})[modelData.toLowerCase()])
                        onToggled: panel.permission(guest.modelData.id, modelData.toLowerCase(), checked)
                    }
                }
            }
        }
    }
}
