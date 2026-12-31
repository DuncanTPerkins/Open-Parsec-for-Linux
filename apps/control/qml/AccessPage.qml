import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Surface {
        Caption { text: t("Guest access"); heading: true }
        RowLayout {
            Caption { text: t("Allow Parsec guests") }
            Toggle { Accessible.name: t("Allow Parsec guests"); checked: config.allow_guests; onToggled: panel.change("allow_guests",checked) }
        }
        RowLayout {
            Caption { text: t("Maximum guests") }
            NumberBox { Accessible.name: t("Maximum guests"); to: 16; value: config.max_guests; onValueModified: panel.change("max_guests",value) }
        }
    }
    Surface {
        visible: s.features.includes("approval")
        Caption { text: t("Connection approval"); heading: true }
        RowLayout {
            Caption { text: t("Ask before accepting connections") }
            Toggle {
                objectName: "requireApproval"; Accessible.name: t("Ask before accepting connections")
                checked: Boolean(config.require_approval)
                onToggled: panel.change("require_approval",checked)
            }
        }
        Caption {
            text: t("Keep this panel running to approve requests, including your own. Unanswered requests expire after 20 seconds. Trust a connected account in Sessions to skip approval on all its devices.")
            muted: true; compact: true
        }
        Repeater {
            model: config.trusted_users || []
            RowLayout {
                required property string modelData
                Caption { text: t("Trusted account #{}").replace("{}",modelData) }
                ActionButton { text: t("Remove"); onClicked: panel.trustAccount(modelData, false) }
            }
        }
    }
    Surface {
        Caption { text: t("Parsec account"); heading: true }
        Caption { text: t("The sign-in window sends your details directly to Parsec."); muted: true }
        RowLayout {
            ActionButton { text: t("Sign in"); onClicked: win.interrupt(text, () => panel.login(false)) }
            ActionButton {
                visible: s.features.includes("logout")
                text: t("Sign out")
                onClicked: win.confirm(t("Sign out of Parsec?"),
                    t("Revoke this host’s saved session and stop hosting. Connected clients will be disconnected."),
                    t("Sign out"), true, () => panel.logout())
            }
            ActionButton { visible: panel.clientAvailable; text: t("Open the Parsec client"); onClicked: panel.openClient() }
        }
    }
    Surface {
        Caption { text: t("Clipboard"); heading: true }
        Caption { text: t("Text only, owner only. Takes effect immediately, no restart."); muted: true }
        Caption { visible: s.plasma; text: t("Always on: the session service uses Plasma’s clipboard.") }
        Toggle {
            visible: !s.plasma; text: t("Sync with my client")
            checked: s.clipboard; onToggled: panel.setClipboard(checked)
        }
    }
}
