import QtQuick
import QtQuick.Controls

ApplicationWindow {
    id: frame
    required property real dragHeight
    required property var translateLabel
    property bool canClose: true
    readonly property bool integrated: !look.systemTitleBar
    readonly property bool maximized: visibility === Window.Maximized
    flags: integrated ? Qt.Window | Qt.FramelessWindowHint : Qt.Window

    function toggleMaximized() {
        if (maximized) showNormal()
        else showMaximized()
    }

    // Under the header so its buttons and menus get first refusal. The
    // compositor owns the drag, including snapping and cross-screen scaling.
    Item {
        objectName: "windowDragArea"
        z: -1
        width: parent.width
        height: frame.dragHeight
        visible: frame.integrated
        DragHandler {
            target: null
            onActiveChanged: if (active) frame.startSystemMove()
        }
        TapHandler { onDoubleTapped: frame.toggleMaximized() }
        TapHandler {
            acceptedButtons: Qt.RightButton
            onTapped: windowMenu.popup()
        }
        Menu {
            id: windowMenu
            MenuItem { text: frame.translateLabel("Minimize"); onTriggered: frame.showMinimized() }
            MenuItem {
                text: frame.translateLabel(frame.maximized ? "Restore" : "Maximize")
                onTriggered: frame.toggleMaximized()
            }
            MenuSeparator {}
            MenuItem {
                text: frame.translateLabel("Close")
                enabled: frame.canClose
                onTriggered: frame.close()
            }
        }
    }

    Rectangle {
        id: rim
        anchors.fill: parent
        z: 10
        visible: frame.integrated && !frame.maximized && frame.visibility !== Window.FullScreen
        color: "transparent"
        border.color: look.colors.line
        border.width: 1

        // Leave the center unobstructed. Corners extend past the narrow
        // edge strips so the diagonal handles are easy to acquire.
        Repeater {
            model: [Qt.TopEdge, Qt.BottomEdge, Qt.LeftEdge, Qt.RightEdge,
                    Qt.TopEdge | Qt.LeftEdge, Qt.TopEdge | Qt.RightEdge,
                    Qt.BottomEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge]
            MouseArea {
                required property int modelData
                readonly property int horizontalEdge: modelData & (Qt.LeftEdge | Qt.RightEdge)
                readonly property int verticalEdge: modelData & (Qt.TopEdge | Qt.BottomEdge)
                readonly property bool corner: !!horizontalEdge && !!verticalEdge
                width: corner ? 12 : horizontalEdge ? 5 : rim.width
                height: corner ? 12 : verticalEdge ? 5 : rim.height
                x: modelData & Qt.RightEdge ? rim.width - width : 0
                y: modelData & Qt.BottomEdge ? rim.height - height : 0
                cursorShape: !corner ? (horizontalEdge ? Qt.SizeHorCursor : Qt.SizeVerCursor) :
                             (modelData === (Qt.TopEdge | Qt.LeftEdge) || modelData === (Qt.BottomEdge | Qt.RightEdge))
                             ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor
                onPressed: frame.startSystemResize(modelData)
            }
        }
    }
}
