import QtQuick
import QtQuick.Shapes
import ".."

// The family mark: a three-quarter ring with a dot where it ends, and a phone inside.
// The ring takes the state colour: gold, amber when something is worth a look, red on a stop.
Item {
    id: root

    property color tone: Theme.accent
    readonly property real u: width / 48   // drawn on a 48 by 48 grid

    implicitWidth: 34
    implicitHeight: 34
    Accessible.ignored: true

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer

        ShapePath {
            strokeColor: Qt.alpha(Theme.c2, 0.16)
            strokeWidth: 3.4 * root.u
            fillColor: "transparent"
            PathAngleArc {
                centerX: 24 * root.u; centerY: 24 * root.u
                radiusX: 18.5 * root.u; radiusY: 18.5 * root.u
                startAngle: 0; sweepAngle: 360
            }
        }
        ShapePath {
            strokeColor: root.tone
            strokeWidth: 3.4 * root.u
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: 24 * root.u; centerY: 24 * root.u
                radiusX: 18.5 * root.u; radiusY: 18.5 * root.u
                startAngle: 135; sweepAngle: 270
            }
        }
    }

    Rectangle {   // the dot at the end of the ring
        x: 37.08 * root.u - width / 2
        y: 37.08 * root.u - height / 2
        width: 5 * root.u
        height: width
        radius: width / 2
        color: Theme.c2
    }

    Rectangle {   // the phone
        anchors.centerIn: parent
        width: 11 * root.u
        height: 19 * root.u
        radius: 2.6 * root.u
        color: "transparent"
        border.color: "#f1e4c8"
        border.width: Math.max(1.2, 1.8 * root.u)
    }
}
