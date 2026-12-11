pragma ComponentBehavior: Bound
import QtQuick
import ".."

// Eight segments: green when done, gold for the current step, amber when it wants a look,
// red when it is stopped. Still: the colour and the words on the page carry the state.
Row {
    id: root

    property var stepStates: []
    property int current: 1
    readonly property int count: 8

    height: 5
    spacing: 5

    Accessible.role: Accessible.ProgressBar
    Accessible.name: qsTr("Step %1 of %2").arg(current).arg(count)

    Repeater {
        model: root.count

        Rectangle {
            required property int index
            readonly property bool isCurrent: index + 1 === root.current
            readonly property string stepState: root.stepStates[index] ?? "waiting"

            width: (root.width - root.spacing * (root.count - 1)) / root.count
            height: root.height
            radius: height / 2
            color: isCurrent && (stepState === "waiting" || stepState === "") ? Theme.accent
                                                                              : Theme.stateColor(stepState)
        }
    }
}
