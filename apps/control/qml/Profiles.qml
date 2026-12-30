import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppPage {
    Caption {
        text: t('Load a profile, review the stream settings, then apply.')
        muted: true
    }
    Surface {
        Caption { heading: true; text: t('Save the current settings as a profile') }
        RowLayout {
            Entry {
                id: profile; objectName: "profileName"; Accessible.name: t("Profile name"); Layout.fillWidth: true
                placeholderText: t("Profile name"); maximumLength: 40; selectByMouse: true
                onAccepted: save.clicked()
            }
            TickBox { id: remember; visible: !config.portal_capture && panel.screens.some(m => m.configurable); text: t("Include the screen modes") }
            ActionButton {
                id: save; text: t("Save"); primary: true; enabled: profile.text.trim().length > 0
                onClicked: if (panel.saveProfile(profile.text,remember.visible && remember.checked)) profile.clear()
            }
        }
    }
    Repeater {
        model: panel.savedProfiles
        Surface {
            required property var modelData
            RowLayout {
                ColumnLayout {
                    Caption { heading: true; text: modelData.label + (modelData.custom ? "" : t("   (built-in)")) }
                    Caption { text: modelData.description; muted: true }
                }
                ActionButton {
                    visible: modelData.custom; danger: true; text: t("Delete")
                    onClicked: win.confirm(t("Delete profile?"),modelData.label,text,true,() => panel.deleteProfile(modelData.name))
                }
                ActionButton { text: t("Load"); enabled: !panel.dirty; onClicked: panel.applyProfile(modelData.name) }
            }
        }
    }
}
