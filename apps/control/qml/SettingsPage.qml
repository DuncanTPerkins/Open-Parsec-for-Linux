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
                objectName: "themeChoice"; Accessible.name: t("Colours")
                Layout.preferredWidth: 285
                property var choices: ["system","light","dark","purple"]
                model: [t("Follow the system"),t("Light"),t("Dark"),t("Parallax purple")]
                currentIndex: choices.indexOf(look.mode)
                onActivated: look.choose(choices[currentIndex])
            }
            Caption { text: t("Language") }
            Choice {
                Accessible.name: t("Language")
                model: ["English","Français"]; Layout.preferredWidth: 285
                currentIndex: s.language === "fr" ? 1 : 0
                enabled: !panel.dirty
                onActivated: panel.language(currentIndex ? "fr" : "en")
            }
            Caption { text: t("Use system title bar") }
            Toggle {
                objectName: "systemTitleBar"
                Accessible.name: t("Use system title bar")
                checked: look.systemTitleBar
                onToggled: look.useSystemTitleBar(checked)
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
                objectName: "hostName"; Accessible.name: t("PC name")
                Layout.preferredWidth: 285
                text: config.name; selectByMouse: true; maximumLength: 60
                onTextEdited: panel.change("name",text)
            }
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
                    t("Install Parallax {}?").replace("{}",s.update), t("Connected clients will be disconnected."),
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
