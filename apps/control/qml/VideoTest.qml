import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    Layout.fillWidth: true
    spacing: 10
    ActionButton {
        text: panel.trText('Test video hardware')
        onClicked: panel.hardware()
        enabled: panel.status.hardware !== panel.trText('Testing hardware…')
    }
    Caption {
        text: panel.status.hardware || panel.trText('Test H.264 and H.265 with synthetic frames. NVDEC tests decoding only.')
        muted: true; compact: true
    }
}
