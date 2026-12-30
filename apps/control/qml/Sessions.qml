import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Surface {
        visible: live.guests.length === 0
        Caption { text: t("No client connected."); heading: true }
        Caption { text: t("Connected clients and their input permissions will appear here."); muted: true }
    }
    Repeater {
        model: live.guests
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
}
