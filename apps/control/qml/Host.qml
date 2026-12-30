import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: hostView
    leftPadding: !s.available ? Math.max(22, (win.width - 740) / 2) : (win.compact ? 16 : 26)
    property var info: s.health
    property bool missing: info.kind === "missing"
    readonly property bool wizard: win.inWizard
    readonly property bool wizardShare: wizard && win.portalStep && !!config.portal_capture && !panel.dirty
    property bool configuring: s.sandbox && !s.standard && s.available && s.features.includes("managed-setup")
    Surface {
        visible: s.sandbox && !s.mode
        Caption { heading: true; text: t("Standard") }
        Caption { text: t("Share up to two monitors after you sign in. No administrator access required.") }
        ActionButton { objectName: "chooseStandard"; primary: true; text: t("Set up Standard"); onClicked: panel.chooseHosting("standard") }
        Divider {}
        Caption { heading: true; text: t("Enhanced") }
        Caption { text: t("Host at boot and change display modes. Requires a native package and administrator approval.") }
        ActionButton { objectName: "chooseEnhanced"; text: t("Set up Enhanced"); onClicked: panel.chooseHosting("enhanced") }
    }
    Surface {
        visible: !!s.mode && !s.available && !missing
        Caption { text: t(s.checking ? "Checking this computer…" : "Could not check the host"); heading: true }
        ActionButton { visible: !s.checking; text: t("Try again"); onClicked: panel.check_host() }
    }
    Surface {
        visible: s.sandbox && s.mode === "enhanced" && missing
        Caption { text: t("Install Enhanced hosting"); heading: true }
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
        RowLayout {
            ActionButton {
                objectName: "setupButton"; visible: Boolean(s.installer.available); primary: true
                text: t(s.installer.format === "pacman" ? "Show package" : "Open installer")
                onClicked: panel.openInstaller(false)
            }
            ActionButton {
                visible: Boolean(s.installer.available) && s.installer.format !== "pacman"
                text: t("Show package"); onClicked: panel.openInstaller(true)
            }
            ActionButton { text: t("Check again"); onClicked: panel.check_host() }
        }
    }
    Surface {
        visible: hostView.configuring && !hostView.wizard
        Caption { heading: true; text: t(s.step === "configure" ? "Configure Enhanced hosting" : "Manage installation") }
        Caption { text: t("Administrator approval assigns this computer’s hosting service to your account. Leave boot hosting off to start manually."); muted: true }
        TickBox { id: boot; text: t("Start hosting at boot"); checked: Boolean(info.boot) }
        Caption { visible: !!info.blocked; color: c.warn; text: t(info.blocked || "") }
        RowLayout {
            ActionButton {
                objectName: "configureHost"; primary: true; enabled: !live.online && !info.blocked && !!info.files
                text: t(s.step === "configure" ? "Configure host" : "Apply startup settings")
                onClicked: panel.manage("install",boot.checked)
            }
            ActionButton {
                visible: s.step !== "configure"; enabled: !live.online
                text: t("Reinstall host"); onClicked: panel.openInstaller(false)
            }
            ActionButton {
                objectName: "removeHost"; text: t("Uninstall host"); danger: true
                onClicked: win.confirm(t("Uninstall host") + "?",
                        t("Stop hosting and remove the native service, helpers and permissions. The Flatpak, settings, saved sign-in and system dependencies stay installed."),
                        t("Uninstall host"), true, () => panel.manage("uninstall",false))
            }
        }
        Caption { visible: live.online; text: t("Stop hosting before changing the installation."); muted: true }
        Caption { visible: s.folder; text: t("Drag the highlighted file into Octopi or Pamac, or select it with your software manager’s local package installer."); muted: true }
    }
    Surface {
        visible: hostView.wizard
        Caption {
            heading: true
            text: t(win.phase === "login" ? "Sign in to Parsec" : win.phase === "confirm" ? "Confirm monitors" :
                    hostView.wizardShare ? "Screen sharing" : live.online ? "Host connected" : "Start hosting")
        }
        Caption {
            visible: !hostView.wizardShare
            text: t(win.phase === "login" ? "The sign-in window sends your details directly to Parsec." :
                    panel.dirty ? "Apply the new capture settings before sharing." :
                    win.phase === "unavailable" ? "The screen sharing portal is unavailable." :
                    live.online ? "Review the system check before connecting." : "Start the host to accept connections.")
            muted: true
        }
        Toggle {
            visible: !s.standard && s.step === "start" && s.features.includes("portal-capture")
            objectName: "wizardPortal"
            text: t("Use the desktop sharing dialog")
            checked: Boolean(config.portal_capture)
            onToggled: panel.change("portal_capture", checked)
        }
        PortalAccess { wizard: true; visible: hostView.wizardShare }
        RowLayout {
            visible: !hostView.wizardShare
            ActionButton {
                objectName: "wizardNext"; primary: true
                text: t(win.phase === "login" ? "Sign in" : panel.dirty ? "Apply and start" :
                        win.phase === "unavailable" ? "Check again" : !live.online ? "Start host" : "Open dashboard")
                onClicked: {
                    if (win.phase === "login") panel.login(true)
                    else if (win.phase === "unavailable" && !panel.dirty) panel.check_host()
                    else if (!live.online || panel.dirty) panel.startSetup()
                    else panel.finishSetup()
                }
            }
            ActionButton { visible: !live.online && win.phase !== "login"; text: t("Sign in again"); onClicked: panel.login(true) }
        }
    }
    Surface {
        visible: s.standard
        RowLayout {
            Caption { text: t("Start hosting at login"); heading: true }
            Toggle {
                objectName: "startAtLogin"
                Accessible.name: t("Start hosting at login")
                enabled: Boolean(info.saved) || s.background
                checked: s.background
                onToggled: panel.setBackground(checked)
            }
        }
        Caption {
            visible: !info.saved || !s.remembered
            text: t(!info.saved ? "Save your sign-in to enable automatic startup." :
                    "Automatic sharing also needs a saved screen permission.")
            muted: true; compact: true
        }
    }
    Surface {
        visible: !!info.kind && !missing && info.kind !== "legacy"
        RowLayout {
            Caption { text: t("System check"); heading: true }
            BusyIndicator { visible: !!s.checking; running: visible; implicitWidth: 26; implicitHeight: 26 }
            ActionButton { text: t("Check again"); enabled: !s.checking; onClicked: panel.check_host() }
        }
        Repeater {
            model: s.checks
            RowLayout {
                required property var modelData
                spacing: 12
                Rectangle {
                    implicitHeight: 9; implicitWidth: 9; radius: 5
                    color: modelData.state === "idle" ? c.dim : modelData.state === "ok" ? c.ok : c.warn
                }
                Caption { text: modelData.title }
                Caption {
                    text: modelData.value; horizontalAlignment: Text.AlignRight
                    color: modelData.state === "warn" ? c.warn : c.text
                }
            }
        }
        RowLayout {
            visible: live.online && !!live.signaling
            Caption { text: t("Parsec connection") }
            Label {
                text: t(live.signaling === "online" ? "Connected" : live.signaling === "connecting" ? "Connecting…" : "Offline")
                color: live.signaling === "online" ? c.ok : c.warn
            }
        }
        Caption { text: t("Connect from another device to test remote access."); muted: true; compact: true }
        VideoTest { visible: !!info.companion && s.available && !s.standard }
        ActionButton { visible: !!info.companion && s.available && !live.online && !hostView.wizard; text: t("Sign in"); onClicked: panel.login(true) }
    }
    Surface {
        visible: s.sandbox && !!s.mode
        Caption { text: t(s.standard ? "Need access before login?" : "Prefer desktop sharing?"); heading: true }
        Caption { visible: s.available && !hostView.configuring && !s.standard; text: t("This native installation has its own installer. Use its original uninstaller to remove it."); muted: true }
        ActionButton {
            objectName: "switchMode"
            text: t(s.standard ? "Switch to Enhanced" : "Switch to Standard")
            onClicked: panel.chooseHosting(s.standard ? "enhanced" : "standard")
        }
    }
    Surface {
        visible: s.available && !hostView.wizard && s.api !== ""
        RowLayout {
            Caption { text: t(s.standard ? "Flatpak" : "Desktop agent"); heading: true }
            Label { text: s.hostVersion + "   ·   API " + s.api; color: c.dim }
        }
        Repeater {
            model: [["Displays","display"],["Capture","capture"],["Audio","audio"],["Remote input","input"],
                    ["Video hardware","encoders"],["Colour","color"],["Protocol","protocol"]]
            RowLayout {
                required property var modelData
                visible: Boolean(s.backends[modelData[1]])
                Caption { text: t(modelData[0]); muted: true }
                Caption { text: (s.backends[modelData[1]] || "").replace(",", ", "); horizontalAlignment: Text.AlignRight }
            }
        }
        Caption {
            visible: s.api === "1.0"
            text: t("This host supports basic controls. Update the host to enable approval and detailed connection diagnostics.")
            muted: true
        }
    }
}
