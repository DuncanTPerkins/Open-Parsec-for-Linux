import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Surface {
        Caption { heading: true; text: t("Appearance") }
        GridLayout {
            columns: 2; rowSpacing: 10; columnSpacing: 16
            Caption { text: t("Colours") }
            Choice {
                objectName: "themeChoice"
                Layout.preferredWidth: 285
                property var choices: ["system","light","dark","purple"]
                model: [t("Follow the system"),t("Light"),t("Dark"),t("Open Parsec purple")]
                currentIndex: choices.indexOf(look.mode)
                onActivated: look.choose(choices[currentIndex])
            }
            Caption { text: t("Language") }
            Choice {
                model: ["English","Français"]; Layout.preferredWidth: 285
                currentIndex: s.language === "fr" ? 1 : 0
                enabled: !panel.dirty
                onActivated: panel.language(currentIndex ? "fr" : "en")
            }
        }
    }
    Surface {
        Caption { text: t("System tray"); heading: true }
        RowLayout {
            Caption { text: t("Minimize to the system tray") }
            Toggle {
                objectName: "minimizeToTray"
                Accessible.name: t("Minimize to the system tray")
                enabled: s.trayAvailable
                checked: s.minimizeToTray
                onToggled: panel.setTrayOption("minimizeToTray", checked)
            }
        }
        RowLayout {
            Caption { text: t("Keep running in the tray when the window closes") }
            Toggle {
                objectName: "closeToTray"
                Accessible.name: t("Keep running in the tray when the window closes")
                enabled: s.trayAvailable
                checked: s.closeToTray
                onToggled: panel.setTrayOption("closeToTray", checked)
            }
        }
        Caption {
            muted: true; compact: true
            text: !s.trayAvailable ? t("No system tray detected. On GNOME, enable an AppIndicator extension to use these options.") :
                  s.onDemand ? t("Hiding the panel keeps hosting active. Choose Quit from the tray to stop hosting.") :
                               t("Click the icon to open the panel. Right-click for host controls or Quit. Quitting leaves hosting active.")
        }
    }
    Surface {
        Caption { text: t("Host"); heading: true }
        RowLayout {
            Caption { text: t("PC name") }
            Entry {
                objectName: "hostName"
                Layout.preferredWidth: 285
                text: config.name; selectByMouse: true; maximumLength: 60
                onTextEdited: panel.change("name",text)
            }
        }
        RowLayout {
            Caption { text: t("Allow Parsec guests") }
            Toggle { checked: config.allow_guests; onToggled: panel.change("allow_guests",checked) }
        }
        RowLayout {
            visible: !config.portal_capture
            Caption { text: t("Maximum guests") }
            NumberBox { to: 16; value: config.max_guests; onValueModified: panel.change("max_guests",value) }
        }
    }
    Surface {
        visible: s.features.includes("approval")
        Caption { text: t("Connection approval"); heading: true }
        RowLayout {
            Caption { text: t("Ask before accepting connections") }
            Toggle {
                objectName: "requireApproval"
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
        visible: !config.portal_capture || s.features.includes("portal-video")
        Caption { text: t("Video hardware"); heading: true }
        RowLayout {
            Caption { text: t("Encoder") }
            Choice {
                Layout.preferredWidth: 240
                property var codes: ["auto","nvenc","vaapi","software"].filter(k =>
                    k === "auto" || k === config.encoder || (s.backends.encoders !== undefined ?
                        s.backends.encoders.split(",").includes(k) : k !== "software"))
                model: codes.map(k => ({"auto": t("Automatic"), "nvenc": "NVIDIA NVENC",
                                      "vaapi": "VA-API", "software": t("Software H.264")})[k])
                currentIndex: Math.max(0,codes.indexOf(config.encoder))
                onActivated: panel.change("encoder",codes[currentIndex])
            }
        }
        Caption {
            visible: config.encoder === "software"
            text: t("Software encoding uses H.264 up to 60 FPS and can increase CPU load.")
            muted: true; compact: true
        }
        RowLayout {
            visible: !config.portal_capture
            Caption { text: t("Full colour range") }
            Toggle { checked: config.full_range; onToggled: panel.change("full_range",checked) }
        }
        Caption { visible: !config.portal_capture; text: t("Try this if black looks grey in the Parsec app. If dark areas lose their detail instead, turn it off again."); muted: true; compact: true }
        RowLayout {
            visible: !config.portal_capture
            Caption { text: t("HDR tone mapping") }
            Toggle {
                objectName: "toneMapping"
                enabled: config.hdr_tonemap !== undefined
                checked: Boolean(config.hdr_tonemap)
                onToggled: panel.change("hdr_tonemap",checked)
            }
        }
        Caption {
            visible: !config.portal_capture
            text: t(config.hdr_tonemap === undefined ? "Update the native host to enable HDR tone mapping." :
                     "Keeps bright details in the SDR stream. Local HDR and SDR displays stay unchanged. Turn off for brighter whites.")
            muted: true; compact: true
        }
        Divider {}
        VideoTest { visible: !s.standard }
    }
    Surface {
        Caption { text: t("Parsec account"); heading: true }
        Caption { text: t("The sign-in window sends your details directly to Parsec."); muted: true }
        RowLayout {
            ActionButton { text: t("Sign in"); onClicked: panel.login(false) }
            ActionButton {
                visible: s.features.includes("logout")
                text: t("Sign out")
                onClicked: win.confirm(t("Sign out of Parsec?"),
                    t("Revoke this host’s saved session and stop hosting. Connected clients will be disconnected."),
                    t("Sign out"), true, () => panel.logout())
            }
            ActionButton { visible: !s.standard; text: t("Open the Parsec client"); onClicked: panel.openClient() }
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
    Surface {
        visible: !s.sandbox
        Caption { text: t("Wi-Fi power saving"); heading: true }
        Caption { text: t("Power saving can freeze the stream for a moment, again and again. Turning it off covers every Wi-Fi network on this PC and lasts after a restart. A laptop uses a little more battery."); muted: true }
        Toggle {
            text: t("Keep Wi-Fi power saving off"); enabled: s.wifi != null && s.systemHelper
            checked: s.wifi === false; onToggled: panel.wifi(!checked)
        }
        Caption { text: t(s.wifi == null ? "Not on Wi-Fi" : s.wifi ? "Power saving is on" : "Power saving is off") }
    }
    Surface {
        visible: !s.sandbox
        Caption { text: t("Updates"); heading: true }
        Caption { text: t("From this project’s GitHub releases, test versions included. Installing one asks for your password and disconnects the current session."); muted: true }
        RowLayout {
            ActionButton {
                enabled: Boolean(s.installed && s.systemHelper)
                text: s.update ? t("Install {}").replace("{}",s.update) : t("Check for updates")
                onClicked: if (!s.update) panel.checkUpdate(); else win.confirm(
                    t("Install Open Parsec {}?").replace("{}",s.update), t("Connected clients will be disconnected."),
                    t("Install"),false,() => panel.installUpdate())
            }
            Caption { text: s.installed ? t("Installed: {}").replace("{}",s.installed) : t("Only for the Arch package.") }
        }
        Divider {}
        Caption { text: t("Password-free actions"); heading: true }
        Caption { text: t(s.passwordFree ? "Active: settings, service and custom resolutions work without a password." :
                    "Off: you are asked for your password when you change settings or the service."); muted: true }
    }
}
