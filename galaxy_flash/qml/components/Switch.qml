import QtQuick
import ".."

// A small on/off switch with its label.
Item {
    id: root

    property string text
    property bool checked: false

    signal toggled(bool on)

    implicitWidth: pill.width + 8 + label.implicitWidth
    implicitHeight: 22
    activeFocusOnTab: true

    Accessible.role: Accessible.CheckBox
    Accessible.name: text
    Accessible.checkable: true
    Accessible.checked: checked
    Accessible.onToggleAction: root.toggled(!root.checked)
    Keys.onSpacePressed: root.toggled(!root.checked)
    Keys.onReturnPressed: root.toggled(!root.checked)

    Rectangle {
        id: pill

        anchors.verticalCenter: parent.verticalCenter
        width: 36
        height: 20
        radius: 10
        color: root.checked ? Qt.alpha(Theme.accent, 0.30) : Qt.alpha(Theme.muted, 0.18)
        border.color: root.checked ? Theme.accent : Theme.line
        border.width: 1

        Rectangle {
            x: root.checked ? 19 : 3
            anchors.verticalCenter: parent.verticalCenter
            width: 14
            height: 14
            radius: 7
            color: root.checked ? Theme.accent : Theme.muted

            Behavior on x { NumberAnimation { duration: Theme.quick } }
        }

        Rectangle {
            anchors.fill: parent
            anchors.margins: -4
            visible: root.activeFocus
            radius: 14
            color: "transparent"
            border.color: Qt.alpha(Theme.accent, 0.7)
            border.width: 2
        }
    }

    Text {
        id: label

        anchors.left: pill.right
        anchors.leftMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        text: root.text
        color: Theme.label
        font.family: Theme.sans
        font.pixelSize: 12
        Accessible.ignored: true
    }

    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            root.forceActiveFocus()
            root.toggled(!root.checked)
        }
    }
}
