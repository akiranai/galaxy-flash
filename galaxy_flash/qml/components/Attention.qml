import QtQuick
import ".."

// A red edge that draws the eye when it appears: three soft pulses, then it holds still at
// full strength. It never loops, so a warning left on screen costs nothing.
Rectangle {
    id: root

    property bool active: visible

    color: "transparent"
    border.color: Theme.alarm
    border.width: 4
    opacity: 0.22

    onActiveChanged: {
        if (active && !Theme.reduceMotion)
            pulses.restart()
        else
            pulses.stop()
    }
    Component.onCompleted: if (active && !Theme.reduceMotion) pulses.restart()

    SequentialAnimation {
        id: pulses

        loops: 3
        onStopped: root.opacity = 0.22
        OpacityAnimator { target: root; from: 0.22; to: 0.7; duration: 450; easing.type: Easing.InOutSine }
        OpacityAnimator { target: root; from: 0.7; to: 0.22; duration: 450; easing.type: Easing.InOutSine }
    }
}
