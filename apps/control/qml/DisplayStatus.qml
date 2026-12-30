import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: display
    required property var screen
    readonly property var request: screen.mode_requested || (live.feeds[screen.number] || {}).mode_requested
    visible: screen.mode_available !== undefined
    Layout.fillWidth: true
    function dimensions(m) {
        if (!m || !m.width) return "—"
        return m.width + " × " + m.height + (m.refresh ? " · " + Number(m.refresh.toFixed(2)) + " Hz" : "")
    }
    Caption {
        text: panel.trText("Host mode") + "   " + display.dimensions(display.screen.current)
        visible: !!display.screen.current
    }
    Caption {
        text: panel.trText(display.screen.mode_available ? "Client can change host resolution" : "Host resolution fixed") +
              (display.screen.mode_reason ? " · " + panel.trText(display.screen.mode_reason) : "")
        compact: true; muted: true
    }
    Caption {
        visible: !!display.request
        text: panel.trText("Requested") + "   " + display.dimensions(display.request) + "    ·    " +
              panel.trText("Applied") + "   " + display.dimensions(display.screen.mode_applied)
        compact: true
    }
    Caption { visible: !!text; text: display.screen.mode_error || ""; color: look.colors.warn }
}
