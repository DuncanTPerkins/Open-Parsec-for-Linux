import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Surface {
        visible: s.needsReview
        Caption { heading: true; text: t("Review recovered settings") }
        Caption { text: t("Check guest access, trusted accounts and sharing options below before hosting.") }
    }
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
        Caption { text: t("Guest access"); heading: true }
        RowLayout {
            Caption { text: t("Allow Parsec guests") }
            Toggle { Accessible.name: t("Allow Parsec guests"); checked: config.allow_guests; onToggled: panel.change("allow_guests",checked) }
        }
        RowLayout {
            visible: !config.portal_capture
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
    ActionButton {
        objectName: "approveSettings"
        visible: s.needsReview && !panel.dirty
        primary: true
        text: t("Confirm access settings")
        onClicked: panel.approveSettings()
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
        visible: !config.portal_capture
        Caption { text: t("Clipboard"); heading: true }
        Caption { text: t("Text only, owner only. Takes effect immediately, no restart."); muted: true }
        Caption { visible: s.plasma; text: t("Always on: the session service uses Plasma’s clipboard.") }
        Toggle {
            visible: !s.plasma; text: t("Sync with my client")
            checked: s.clipboard; onToggled: panel.setClipboard(checked)
        }
    }
}
