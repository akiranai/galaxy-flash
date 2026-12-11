pragma ComponentBehavior: Bound
import QtQuick
import ".."

// Collapsible tail of the session log.
Item {
    id: root

    property var lines: []
    property bool open: false
    readonly property int headerHeight: 32
    readonly property int bodyHeight: 150

    implicitHeight: headerHeight + (open ? bodyHeight : 0)

    Rectangle {
        width: parent.width
        height: 1
        color: Theme.divider
    }

    Item {
        id: header

        width: parent.width
        height: root.headerHeight
        activeFocusOnTab: true

        Accessible.role: Accessible.Button
        Accessible.name: root.open ? qsTr("Hide log") : qsTr("Show log")
        Accessible.onPressAction: root.open = !root.open
        Keys.onSpacePressed: root.open = !root.open
        Keys.onReturnPressed: root.open = !root.open

        Caps {
            id: title

            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: (root.open ? "\u2013 " : "+ ") + qsTr("Log")
            color: header.activeFocus || headerMouse.containsMouse ? Theme.text : Theme.label
        }

        Switch {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: root.open
            text: qsTr("Reduce motion")
            checked: Theme.reduceMotion
            z: 1
            onToggled: on => Theme.setReduceMotion(on)
        }

        Text {
            anchors.left: title.right
            anchors.leftMargin: 16
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: !root.open
            horizontalAlignment: Text.AlignRight
            text: root.lines.length > 0 ? root.lines[root.lines.length - 1] : ""
            elide: Text.ElideRight
            color: Theme.label
            font.family: Theme.mono
            font.pixelSize: Theme.monoSize - 1
        }

        MouseArea {
            id: headerMouse

            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.open = !root.open
        }
    }

    Loader {
        anchors.top: header.bottom
        width: parent.width
        height: root.bodyHeight
        active: root.open

        sourceComponent: Rectangle {
            radius: Theme.controlRadius
            color: Qt.alpha(Theme.bg, 0.6)
            border.color: Theme.line
            border.width: 1

            ListView {
                id: list

                anchors.fill: parent
                anchors.margins: 8
                clip: true
                model: root.lines
                boundsBehavior: Flickable.StopAtBounds
                onCountChanged: positionViewAtEnd()
                Component.onCompleted: positionViewAtEnd()

                delegate: Text {
                    required property string modelData

                    width: list.width
                    text: modelData
                    wrapMode: Text.WrapAnywhere
                    color: Theme.muted
                    font.family: Theme.mono
                    font.pixelSize: Theme.monoSize
                }
            }
        }
    }
}
