pragma ComponentBehavior: Bound
import QtQuick
import ".."

// A phone drawn in line. mode: normal | download | flashing | booting
// It only moves while `active` (the app is waiting for the phone), and never with Reduce motion.
Item {
    id: root

    property string mode: "normal"
    property bool active: true
    property real fill: 0          // 0..1, how much is written, shown while flashing
    readonly property color tone: mode === "flashing" ? Theme.alarm
                                : mode === "download" ? Theme.accent : Theme.c2

    implicitWidth: 70
    implicitHeight: 128

    Accessible.role: Accessible.Graphic
    Accessible.name: qsTr("Phone: %1").arg(mode)

    Rectangle {
        id: body

        anchors.fill: parent
        radius: width * 0.18
        color: Theme.tile
        border.color: root.tone
        border.width: 1.8
    }

    Rectangle {
        id: screen

        anchors.fill: body
        anchors.margins: Math.round(root.width * 0.12)
        radius: root.width * 0.08
        color: Theme.tile
    }

    Rectangle {   // the earpiece
        anchors.horizontalCenter: body.horizontalCenter
        y: screen.y + 5
        width: root.width * 0.2
        height: 2
        radius: 1
        color: Qt.alpha(root.tone, 0.6)
    }

    // download mode: an arrow dropping into a tray
    Item {
        anchors.centerIn: screen
        width: screen.width * 0.5
        height: width
        visible: root.mode === "download"

        Rectangle { id: shaft; anchors.horizontalCenter: parent.horizontalCenter; width: 2; height: parent.height * 0.6; radius: 1; color: root.tone }
        Rectangle { x: parent.width / 2 - width + 1; y: shaft.height - height * 0.8; width: parent.width * 0.42; height: 2; radius: 1; rotation: 45; transformOrigin: Item.Right; color: root.tone }
        Rectangle { x: parent.width / 2 - 1; y: shaft.height - height * 0.8; width: parent.width * 0.42; height: 2; radius: 1; rotation: -45; transformOrigin: Item.Left; color: root.tone }
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 2; radius: 1; color: root.tone }
    }

    // flashing: the screen fills from the bottom as the images are written
    Rectangle {
        anchors.left: screen.left
        anchors.right: screen.right
        anchors.bottom: screen.bottom
        visible: root.mode === "flashing"
        height: screen.height * Math.max(0, Math.min(1, root.fill))
        radius: 3
        color: Qt.alpha(Theme.alarm, 0.4)
    }

    // booting: three dots taking turns
    Row {
        id: dots

        anchors.centerIn: screen
        spacing: 5
        visible: root.mode === "booting"

        Repeater {
            model: 3

            Rectangle {
                id: dot

                required property int index
                readonly property bool moving: dots.visible && root.visible && root.active && !Theme.reduceMotion

                width: 6
                height: 6
                radius: 3
                color: root.tone
                opacity: 0.6
                onMovingChanged: if (!moving) opacity = 0.6

                SequentialAnimation on opacity {
                    running: dot.moving
                    loops: Animation.Infinite
                    PauseAnimation { duration: dot.index * 220 }
                    OpacityAnimator { from: 0.25; to: 1; duration: 260 }
                    OpacityAnimator { from: 1; to: 0.25; duration: 260 }
                    PauseAnimation { duration: (2 - dot.index) * 220 + 200 }
                }
            }
        }
    }
}
