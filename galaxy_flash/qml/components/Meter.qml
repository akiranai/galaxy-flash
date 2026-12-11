import QtQuick
import ".."

// A slim progress bar: gold over a faint track. `value` 0..1.
Item {
    id: root

    property real value: 0
    property color color: Theme.accent
    readonly property real shown: Math.max(0, Math.min(1, value))

    implicitWidth: 240
    implicitHeight: 8

    Accessible.role: Accessible.ProgressBar
    Accessible.name: qsTr("%1 percent").arg(Math.round(shown * 100))

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: Theme.track
    }

    Rectangle {
        width: Math.max(root.shown > 0 ? height : 0, root.width * root.shown)
        height: root.height
        radius: height / 2
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Qt.tint(root.color, Qt.alpha(Theme.bg, 0.45)) }
            GradientStop { position: 1; color: root.color }
        }
    }
}
