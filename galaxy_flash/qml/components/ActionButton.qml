import QtQuick
import ".."

// primary: the one filled gold button · ghost: gold outline · danger: rose outline
Item {
    id: root

    property string text
    property string kind: "primary"
    readonly property color tone: kind === "danger" ? Theme.rose : Theme.accent
    readonly property bool solid: kind === "primary"
    readonly property bool down: mouse.pressed || keyDown
    property bool keyDown: false

    signal clicked()

    implicitWidth: label.implicitWidth + 40
    implicitHeight: solid ? Theme.buttonHeight : Theme.buttonHeight - 6
    activeFocusOnTab: true
    opacity: enabled ? 1 : 0.45

    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: root.clicked()

    Keys.onPressed: event => {
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            root.keyDown = true
            event.accepted = true
        }
    }
    Keys.onReleased: event => {
        if (root.keyDown && !event.isAutoRepeat) {
            root.keyDown = false
            root.clicked()
            event.accepted = true
        }
    }
    onActiveFocusChanged: if (!activeFocus) keyDown = false

    Rectangle {
        anchors.fill: parent
        radius: Theme.controlRadius
        color: root.solid ? (root.down ? Qt.darker(root.tone, 1.15) : mouse.containsMouse ? Qt.lighter(root.tone, 1.08) : root.tone)
                          : Qt.alpha(root.tone, root.down ? 0.24 : mouse.containsMouse ? 0.14 : 0)
        border.color: root.tone
        border.width: root.solid ? 0 : 1

        Behavior on color { ColorAnimation { duration: Theme.quick } }
    }

    Rectangle {   // keyboard focus: a gold outline, a little away from the button
        anchors.fill: parent
        anchors.margins: -4
        visible: root.activeFocus
        radius: Theme.controlRadius + 4
        color: "transparent"
        border.color: root.solid ? Theme.text : Qt.alpha(Theme.accent, 0.7)
        border.width: 2
    }

    Text {
        id: label

        anchors.centerIn: parent
        width: Math.min(implicitWidth, root.width - 24)
        text: root.text
        elide: Text.ElideRight
        color: root.solid ? Theme.accentInk : root.tone
        font.family: Theme.sans
        font.pixelSize: Theme.bodySize
        font.weight: Font.Bold
        Accessible.ignored: true
    }

    MouseArea {
        id: mouse

        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            root.forceActiveFocus()
            root.clicked()
        }
    }
}
