import QtQuick
import QtQuick.Controls

Row {
    id: controls
    required property AppWindow frame
    visible: frame.integrated
    spacing: 3

    component WindowButton: ToolButton {
        id: button
        property bool destructive: false
        readonly property bool highlightClose: destructive && (hovered || down)
        width: 34
        height: 34
        padding: 0
        display: AbstractButton.IconOnly
        icon.width: 16
        icon.height: 16
        icon.color: highlightClose ? "white" : look.colors.text
        opacity: !enabled ? 0.4 : controls.frame.active || hovered || visualFocus ? 1 : 0.68
        Accessible.name: text
        ToolTip.visible: hovered || visualFocus
        ToolTip.text: text
        ToolTip.delay: 500
        background: Rectangle {
            radius: width / 2
            color: button.highlightClose ? (button.down ? "#a52232" : "#c52c40") :
                   button.down ? look.colors.line : button.hovered ? look.colors.hover : "transparent"
            border.width: button.visualFocus ? 2 : 0
            border.color: look.colors.accent
        }
    }

    WindowButton {
        objectName: "windowMinimize"
        icon.source: "icons/window-minimize.svg"
        text: controls.frame.translateLabel("Minimize")
        onClicked: controls.frame.showMinimized()
    }
    WindowButton {
        objectName: "windowMaximize"
        icon.source: controls.frame.maximized ? "icons/window-restore.svg" : "icons/window-maximize.svg"
        text: controls.frame.translateLabel(controls.frame.maximized ? "Restore" : "Maximize")
        onClicked: controls.frame.toggleMaximized()
    }
    WindowButton {
        objectName: "windowClose"
        icon.source: "icons/window-close.svg"
        text: controls.frame.translateLabel("Close")
        destructive: true
        enabled: controls.frame.canClose
        onClicked: controls.frame.close()
    }
}
