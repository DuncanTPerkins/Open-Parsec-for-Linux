import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: hostView
    leftPadding: !s.available || win.setupPage ? Math.max(22, (win.width - 660) / 2) : (win.compact ? 16 : 26)
    topPadding: wizard ? Math.max(0, (height - wizardCard.implicitHeight) / 2 - 32) : 0
    readonly property var info: s.health
    readonly property bool missing: info.kind === "missing"
    readonly property bool converting: Boolean(config.portal_capture)
    readonly property bool managed: s.features.includes("managed-setup")
    readonly property bool installing: s.step === "configure" || converting
    readonly property bool wizard: s.available && !installing && !win.hostingSettings &&
                                   (win.inWizard || win.phase === "login")
    readonly property bool canInstall: !live.online && !panel.dirty
    Surface {
        visible: !s.available && !missing
        Caption { text: t(s.checking ? "Checking this computer…" : "Could not check the host"); heading: true }
        ActionButton { visible: !s.checking; text: t("Try again"); onClicked: panel.check_host() }
    }
    Surface {
        visible: s.sandbox && missing && !hostView.wizard
        Caption { text: t("Install the Parallax host"); heading: true }
        Caption {
            text: t("The system service captures displays and sends keyboard and mouse input without a screen picker. Installation requires administrator approval.")
        }
        Caption {
            text: s.installer.available ? t("Open the bundled package in your software manager, approve installation, then return here.") :
                  t(s.installer.reason || "Checking this computer…")
        }
        Caption { visible: !!s.installer.package; text: s.installer.package || ""; muted: true; compact: true }
        Caption {
            visible: s.installer.format === "pacman" || s.folder
            text: t("Drag the highlighted file into Octopi or Pamac, or select it with your software manager’s local package installer.")
        }
        Caption { visible: s.waitingInstall; text: t("Waiting for the desktop agent…"); color: c.accent }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            ActionButton {
                objectName: "setupButton"; visible: Boolean(s.installer.available); primary: true; enabled: hostView.canInstall
                text: t(s.installer.format === "pacman" ? "Show package" : "Open installer")
                onClicked: panel.openInstaller(false)
            }
            ActionButton {
                visible: Boolean(s.installer.available) && s.installer.format !== "pacman"
                enabled: hostView.canInstall
                text: t("Show package"); onClicked: panel.openInstaller(true)
            }
            ActionButton { text: t("Check again"); onClicked: panel.check_host() }
        }
    }
    Surface {
        visible: s.available && !missing && !hostView.wizard && (hostView.managed || hostView.converting)
        Caption { heading: true; text: t(hostView.installing ? "Set up direct capture" : "System service") }
        Caption {
            visible: hostView.installing
            text: t("The host can capture your displays and control this computer without asking you to share a screen. Only enable this on a computer you trust.")
        }
        Caption {
            visible: hostView.converting
            text: t("Guest access will be turned off and trusted accounts will be cleared. Review Access before inviting guests again.")
            muted: true
        }
        Caption {
            visible: hostView.managed
            text: t("Leave boot hosting off to start manually. Hosting at boot allows connections before login.")
            muted: true
        }
        TickBox {
            id: boot; objectName: "bootHosting"
            visible: hostView.managed; text: t("Start hosting at boot")
            checked: !hostView.converting && Boolean(info.boot)
        }
        Caption { visible: !!info.blocked; color: c.warn; text: t(info.blocked || "") }
        Caption {
            visible: live.online || info.service === "active"
            text: t("Stop hosting before changing the installation."); muted: true
        }
        Caption {
            visible: hostView.converting && !s.features.includes("direct-setup")
            text: t("Update the system package before configuring the service.")
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            ActionButton {
                objectName: "configureHost"; primary: true
                enabled: hostView.canInstall && !info.blocked && !!info.files && info.service !== "active" &&
                         (!hostView.converting || s.features.includes("direct-setup"))
                text: t(hostView.installing ? "Enable direct capture" : "Apply startup settings")
                onClicked: panel.manage("install",boot.checked)
            }
            ActionButton {
                visible: s.sandbox && hostView.managed && (!hostView.installing || !info.files ||
                         (hostView.converting && !s.features.includes("direct-setup")))
                enabled: hostView.canInstall
                text: t("Reinstall host"); onClicked: panel.openInstaller(false)
            }
            ActionButton {
                visible: s.sandbox && hostView.managed && (!hostView.installing || win.hostingSettings)
                objectName: "removeHost"; text: t("Uninstall host"); danger: true
                onClicked: win.confirm(t("Uninstall host") + "?",
                        t("Stop hosting and remove the native service, helpers and permissions. The Flatpak, settings, saved sign-in and system dependencies stay installed."),
                        t("Uninstall host"), true, () => panel.manage("uninstall",false))
            }
        }
        Caption { visible: s.folder; text: t("Drag the highlighted file into Octopi or Pamac, or select it with your software manager’s local package installer."); muted: true }
    }
    Surface {
        id: wizardCard
        visible: hostView.wizard
        Caption {
            heading: true
            text: t(win.phase === "login" ? "Sign in to Parsec" : live.online ? "Host connected" : "Start hosting")
        }
        Caption {
            text: t(win.phase === "login" ? "Sign in with the account you use to connect to this computer." :
                    live.online ? "Check your connection on Home." : "Start the host to accept connections.")
            muted: true
        }
        RowLayout {
            ActionButton {
                objectName: "wizardNext"; primary: true
                text: t(win.phase === "login" ? "Sign in" : live.online ? "Open Home" : "Start host")
                onClicked: {
                    if (win.phase === "login") panel.login(true)
                    else if (!live.online) panel.startSetup()
                    else panel.finishSetup()
                }
            }
            ActionButton { visible: !live.online && win.phase !== "login"; text: t("Sign in again"); onClicked: panel.login(true) }
        }
    }
    Surface {
        visible: s.available && !hostView.managed && !hostView.converting && !hostView.wizard
        Caption { text: t("This native installation has its own installer. Use its original uninstaller to remove it."); muted: true }
    }
}
