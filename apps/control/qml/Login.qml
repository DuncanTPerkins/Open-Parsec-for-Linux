import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

AppWindow {
    id: loginWindow
    dragHeight: headingRow.y + headingRow.height + 26
    translateLabel: function(label) { return login.trText(label) }
    canClose: !login.busy
    objectName: "signInWindow"
    title: "Parallax · " + login.trText("Sign in")
    width: 500; height: content.implicitHeight + 54
    minimumWidth: 430; minimumHeight: content.implicitHeight + 54
    color: look.colors.window
    palette.window: look.colors.window
    palette.windowText: look.colors.text
    palette.text: look.colors.text
    palette.base: look.colors.field
    palette.highlight: look.colors.accent
    palette.highlightedText: look.colors.on_accent
    palette.placeholderText: look.colors.dim
    onClosing: function(event) { event.accepted = !login.busy }
    Shortcut { sequences: [StandardKey.Cancel]; enabled: !login.busy; onActivated: loginWindow.close() }
    function submit() {
        if (!login.busy && password.text && email.text.trim()) {
            login.submit(email.text,password.text,code.text)
            password.clear()
            code.clear()
        }
    }
    ColumnLayout {
        id: content
        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
        anchors.margins: 26; spacing: 12
        RowLayout {
            id: headingRow
            Layout.fillWidth: true
            Layout.rightMargin: loginWindow.integrated ? -14 : 0
            Image { source: "../assets/openparsec.svg"; sourceSize: Qt.size(36,36) }
            Caption { text: login.trText("Sign in to Parsec"); heading: true }
            WindowControls { frame: loginWindow }
        }
        Caption {
            text: login.standard ? login.trText("This unofficial app sends your details directly to https://kessel-api.parsec.app. Only the session is saved in the desktop keyring when available.") :
                  login.trText("This unofficial helper sends your details directly to https://kessel-api.parsec.app. Administrator approval saves the session on this PC.")
            muted: true
        }
        Caption {
            visible: login.restart
            text: login.trText("Signing in restarts hosting and disconnects clients."); color: look.colors.warn
        }
        Label { text: login.trText("Email") }
        Entry { id: email; objectName: "email"; Accessible.name: login.trText("Email"); enabled: !login.busy; focus: true; Layout.fillWidth: true; onAccepted: password.forceActiveFocus() }
        Label { text: login.trText("Password") }
        Entry {
            id: password; objectName: "password"; Accessible.name: login.trText("Password")
            enabled: !login.busy; echoMode: TextInput.Password; Layout.fillWidth: true
            onAccepted: loginWindow.submit()
        }
        Label { text: login.trText("2FA code (optional)") }
        Entry {
            id: code; objectName: "code"; Accessible.name: login.trText("2FA code (optional)")
            enabled: !login.busy; echoMode: TextInput.Password; Layout.fillWidth: true
            onAccepted: loginWindow.submit()
        }
        Caption { visible: !!login.error; text: login.error; color: look.colors.warn }
        RowLayout {
            Layout.topMargin: 6; Layout.alignment: Qt.AlignRight
            BusyIndicator { running: login.busy; visible: running; implicitWidth: 26; implicitHeight: 26 }
            ActionButton { text: login.trText("Cancel"); enabled: !login.busy; onClicked: loginWindow.close() }
            ActionButton {
                objectName: "submitLogin"
                primary: true; text: login.trText("Sign in")
                enabled: !login.busy && !!email.text.trim() && !!password.text
                onClicked: loginWindow.submit()
            }
        }
    }
}
