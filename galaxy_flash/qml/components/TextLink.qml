import QtQuick
import ".."

// A small secondary action, written as an underlined line of text.
Text {
    id: root

    signal clicked()

    color: activeFocus || mouse.containsMouse ? Theme.text : Theme.accentText
    font.family: Theme.sans
    font.pixelSize: Theme.smallSize
    font.underline: true
    activeFocusOnTab: true

    Accessible.role: Accessible.Link
    Accessible.name: text
    Accessible.onPressAction: root.clicked()
    Keys.onSpacePressed: root.clicked()
    Keys.onReturnPressed: root.clicked()

    Rectangle {   // keyboard focus
        anchors.fill: parent
        anchors.margins: -4
        visible: root.activeFocus
        radius: 6
        color: "transparent"
        border.color: Qt.alpha(Theme.accent, 0.7)
        border.width: 2
    }

    MouseArea {
        id: mouse

        anchors.fill: parent
        anchors.margins: -8
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
}
