import QtQuick
import QtQuick.Shapes
import ".."

// The house gauge: a thin ring with the reading in the middle. `value` 0..1, from 12 o'clock.
// `spinning` shows a travelling arc while the amount is not known yet. Only the first draw
// sweeps; later readings move the arc at once. Children are centred inside the ring.
Item {
    id: root

    property real value: 0
    property bool spinning: false
    property color color: Theme.accent
    property real thickness: 8
    default property alias content: centre.data

    readonly property real radius: Math.min(width, height) / 2 - thickness - 6
    readonly property bool turning: spinning && !Theme.reduceMotion
    readonly property real shown: turning ? 0.18 : spinning ? 0 : Math.max(0, Math.min(1, value)) * grown
    property real grown: 1   // 0 → 1 once, on the first draw

    implicitWidth: 220
    implicitHeight: 220

    Accessible.role: Accessible.ProgressBar
    Accessible.name: qsTr("%1 percent").arg(Math.round(value * 100))

    Component.onCompleted: if (!Theme.reduceMotion && !spinning && value > 0.02) sweep.start()

    NumberAnimation {
        id: sweep

        target: root
        property: "grown"
        from: 0
        to: 1
        duration: Theme.sweepMs
        easing.type: Easing.OutCubic
    }

    Shape {
        id: ring

        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeColor: Theme.track
            strokeWidth: root.thickness
            fillColor: "transparent"
            // not known and nothing may move: a dashed ring says "no reading" without claiming zero
            strokeStyle: root.spinning && !root.turning ? ShapePath.DashLine : ShapePath.SolidLine
            dashPattern: [1.5, 2]
            PathAngleArc {
                centerX: root.width / 2; centerY: root.height / 2
                radiusX: root.radius; radiusY: root.radius
                startAngle: 0; sweepAngle: 360
            }
        }

        // a still glow: two wider, faint copies of the arc, no blur pass
        ShapePath {
            strokeColor: Qt.alpha(root.color, root.shown > 0 ? 0.07 : 0)
            strokeWidth: root.thickness + 9
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: root.width / 2; centerY: root.height / 2
                radiusX: root.radius; radiusY: root.radius
                startAngle: -90; sweepAngle: 360 * root.shown
            }
        }
        ShapePath {
            strokeColor: Qt.alpha(root.color, root.shown > 0 ? 0.16 : 0)
            strokeWidth: root.thickness + 4
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: root.width / 2; centerY: root.height / 2
                radiusX: root.radius; radiusY: root.radius
                startAngle: -90; sweepAngle: 360 * root.shown
            }
        }
        ShapePath {
            strokeColor: root.shown > 0 ? root.color : "transparent"
            strokeWidth: root.thickness
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: root.width / 2; centerY: root.height / 2
                radiusX: root.radius; radiusY: root.radius
                startAngle: -90; sweepAngle: 360 * root.shown
            }
        }

        RotationAnimator on rotation {
            from: 0
            to: 360
            duration: 1400
            loops: Animation.Infinite
            running: root.turning && root.visible
            onRunningChanged: if (!running) ring.rotation = 0
        }
    }

    Item {
        id: centre

        anchors.centerIn: parent
        width: root.radius * 2 - root.thickness * 2
        height: width
    }
}
