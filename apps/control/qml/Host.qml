import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    id: hostView
    leftPadding: !s.available ? Math.max(22, (win.width - 740) / 2) : (win.compact ? 16 : 26)
    property var info: s.health
    property bool missing: info.kind === "missing"
    property bool managed: ["pacman","dpkg","rpm"].includes(info.kind)
    property bool needsSetup: s.sandbox && !!info.kind && (!info.current || !s.available)
    property bool wizard: s.sandbox && !!info.current && s.available && ["login","start","verify"].includes(s.step)
    function manage(action, startup) {
        let remove = action === "uninstall"
        let title = t(remove ? "Uninstall host" : action === "install" ? "Install host" : info.current && !info.update ? "Reinstall host" : "Update host")
        let message = remove ? t("Stop hosting and remove the native service, helpers and permissions. The Flatpak, settings, saved sign-in and system dependencies stay installed.") :
                t("Install the bundled host and its dependencies with administrator approval. Your active local account will be allowed to control hosting and apply settings without a password.") +
                " " + t(startup ? "Hosting will start at boot." : "Hosting will start on demand.")
        if (remove && info.kind === "pacman") message += " " + t("This removes the open-parsec package with pacman.")
        if (action !== "install") message += " " + t("Connected clients will be disconnected.")
        win.confirm(title + "?",message,title,remove,() => panel.manage(action,startup))
    }
    Surface {
        visible: !info.kind
        Caption { text: t(s.checking ? "Checking this computer…" : "Could not check the host"); heading: true }
        Caption {
            visible: !s.checking; muted: true
            text: t("Check that Python 3 is installed on this computer and that the Flatpak has permission to run host commands.")
        }
        ActionButton { visible: !s.checking; text: t("Try again"); onClicked: panel.check_host() }
    }
    Caption {
        visible: s.step === 'removed' && missing
        text: t("Host removed. Your settings and saved sign-in are still on this PC.")
        color: c.ok
    }
    Surface {
        visible: needsSetup && !managed
        Caption {
            heading: true
            text: t(missing ? "Set up this computer" : info.current ? "Repair the host" : "Update the host")
        }
        Caption {
            text: t(missing ? "Step 1 of 3 · Install the host, sign in to Parsec, then start hosting." :
                     "Keep your settings and saved sign-in while replacing the host and its helpers.")
        }
        Divider {}
        Caption { text: t("Open Parsec host {}").replace("{}",s.version); heading: true }
        Caption { text: t("Includes the streaming service, session helper and desktop controls. Your software manager may install missing dependencies."); muted: true }
        TickBox { id: boot; text: t("Start hosting at boot"); checked: Boolean(info.boot) }
        Caption { text: t("Leave this off to start manually and stop when you quit the panel."); muted: true }
        Caption { text: t("The Flatpak can run host commands. Administrator approval lets your active local account control this service and apply settings without another password."); muted: true }
        Caption { visible: !!info.blocked; color: c.warn; text: t(info.blocked || "") }
        RowLayout {
            ActionButton {
                objectName: "setupButton"
                visible: !info.blocked && !info.newer
                text: t(missing ? "Install host" : info.current && !info.update ? "Reinstall host" : "Update host")
                primary: true
                onClicked: hostView.manage(missing ? "install" : "reinstall",boot.checked)
            }
            ActionButton { visible: !!info.companion; text: t("Reconnect"); onClicked: panel.reopen() }
            ActionButton { text: t("Check again"); onClicked: panel.check_host() }
            ActionButton { visible: missing; text: t("Close"); onClicked: panel.close(true) }
        }
    }
    Surface {
        visible: managed
        Caption { text: t("Managed by your distribution") + "  ·  " + info.kind; heading: true }
        Caption { text: t("Use your software manager for host updates and removal.") }
    }
    Surface {
        visible: hostView.wizard
        Caption { text: t(s.step === "login" ? "Step 2 of 3 · Sign in to Parsec" : live.online ? "Host connected" : "Step 3 of 3 · Start hosting"); heading: true }
        Caption {
            text: t(s.step === "login" ? "The native sign-in window sends your details to Parsec. Approve saving the session on this computer." :
                   live.online ? "The local service is responding. Review the checks below before connecting from another computer." :
                   "Start the session helper and the streaming service. You can stop them from the header.")
            muted: true
        }
        RowLayout {
            ActionButton {
                primary: true
                text: t(s.step === "login" ? "Sign in" : live.online ? "Open dashboard" : "Start host")
                onClicked: if (s.step === "login") panel.login(true); else if (live.online) panel.finishSetup(); else panel.service("start")
            }
            ActionButton { visible: !live.online && s.step !== "login"; text: t("Sign in again"); onClicked: panel.login(true) }
        }
    }
    Surface {
        visible: s.available && s.api !== ""
        RowLayout {
            Caption { text: t("Desktop agent"); heading: true }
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
        visible: !!info.kind && !missing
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
        VideoTest { visible: !!info.companion && s.available }
        ActionButton { visible: !!info.companion && s.available && !live.online && !hostView.wizard; text: t("Sign in"); onClicked: panel.login(true) }
    }
    Surface {
        visible: s.sandbox && ["native","pacman"].includes(info.kind)
        Caption { text: t("Manage installation"); heading: true }
        Caption { text: t("Reinstalling or uninstalling disconnects clients. Your settings and saved sign-in are kept."); muted: true }
        RowLayout {
            ActionButton {
                visible: info.kind === "native" && !!info.current && s.available && !info.blocked && !info.newer
                text: t(info.update ? "Update host" : "Reinstall host"); onClicked: hostView.manage("reinstall",info.boot)
            }
            ActionButton {
                objectName: "removeHost"; text: t("Uninstall host"); danger: true
                onClicked: hostView.manage("uninstall",info.boot)
            }
        }
    }
}
