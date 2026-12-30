import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: hostView
    leftPadding: !s.available ? Math.max(22, (win.width - 740) / 2) : (win.compact ? 16 : 26)
    property var info: s.health
    property bool missing: info.kind === "missing"
    property bool wizard: s.sandbox && s.available && ["login","start","verify"].includes(s.step)
    property bool configuring: s.sandbox && !s.standard && s.available && s.features.includes("managed-setup")
    Surface {
        visible: s.sandbox && !s.mode
        Caption { heading: true; text: t("Host from this computer") }
        Caption { text: t("Choose how Open Parsec can access your desktop. You can switch later from Host."); muted: true }
        Divider {}
        Caption { heading: true; text: t("Standard") }
        Caption { text: t("Share up to two monitors from your signed-in desktop. You choose whether to allow input, audio and clipboard access. No administrator password required.") }
        ActionButton { objectName: "chooseStandard"; primary: true; text: t("Set up Standard"); onClicked: panel.chooseHosting("standard") }
        Divider {}
        Caption { heading: true; text: t("Enhanced") }
        Caption { text: t("Host at boot, use direct capture and change display modes. Requires a native package and administrator approval.") }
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
        Caption { text: t(s.step === "login" ? "Sign in to Parsec" : live.online && config.portal_capture ? "Sharing permissions" : live.online ? "Host connected" : "Start hosting"); heading: true }
        Caption {
            text: t(s.step === "login" ? "The sign-in window sends your details directly to Parsec." :
                  config.portal_capture ? "Screen sharing requires a signed-in desktop. Approve the desktop dialog here before connecting remotely." :
                  live.online ? "The local service is responding. Review the checks below before connecting from another computer." :
                  "Start the session helper and the streaming service. You can stop them from the header.")
            muted: true
        }
        Toggle {
            visible: !s.standard && s.step === "start" && s.features.includes("portal-capture")
            objectName: "wizardPortal"
            text: t("Use the desktop sharing dialog")
            checked: Boolean(config.portal_capture)
            onToggled: panel.change("portal_capture", checked)
        }
        PortalAccess {
            wizard: true
            visible: Boolean(s.step !== "login" && config.portal_capture && live.online && live.portal && !panel.dirty)
        }
        RowLayout {
            ActionButton {
                objectName: "wizardNext"; primary: true
                visible: Boolean(s.step === "login" || !live.online || panel.dirty || !config.portal_capture || s.sharing)
                text: t(s.step === "login" ? "Sign in" : panel.dirty ? "Apply and start" : !live.online ? "Start host" : "Open dashboard")
                onClicked: {
                    if (s.step === "login") panel.login(true)
                    else if (!live.online || panel.dirty) panel.startSetup()
                    else panel.finishSetup()
                }
            }
            ActionButton { visible: !live.online && s.step !== "login"; text: t("Sign in again"); onClicked: panel.login(true) }
        }
    }
    Surface {
        visible: s.standard
        Caption { text: t("Standard hosting"); heading: true }
        Toggle {
            text: t("Start hosting at login")
            enabled: Boolean(info.saved) || s.background
            checked: s.background
            onToggled: panel.setBackground(checked)
        }
        Caption { text: t("A saved sign-in and a remembered screen permission are needed for automatic sharing. Your desktop may ask again."); muted: true }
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
        visible: s.available && s.api !== ""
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
}
