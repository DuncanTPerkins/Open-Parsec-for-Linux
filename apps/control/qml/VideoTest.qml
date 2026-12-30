import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    Layout.fillWidth: true
    spacing: 10
    ActionButton {
        text: panel.trText('Test video hardware')
        onClicked: panel.hardware()
        enabled: (panel.status.backends.encoders === undefined || panel.status.features.includes("hardware-test"))
                 && panel.status.hardware !== panel.trText('Testing hardware…')
    }
    Caption {
        text: panel.status.backends.encoders !== undefined && !panel.status.features.includes("hardware-test") ?
              panel.trText("Install FFmpeg on the host to run the video tests.") : panel.status.hardware || panel.trText('Test H.264 and H.265 with synthetic frames. NVDEC tests decoding only.')
        muted: true; compact: true
    }
}
