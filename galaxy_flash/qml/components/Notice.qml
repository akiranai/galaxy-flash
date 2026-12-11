import QtQuick
import ".."

// The red box for things that cannot be undone. The loudest thing in the window.
Item {
    id: root

    property string title
    property string text

    implicitWidth: 300
    implicitHeight: column.implicitHeight + 24

    Accessible.role: Accessible.AlertMessage
    Accessible.name: title + ". " + text

    Attention {
        anchors.fill: parent
        anchors.margins: -4
        radius: 14
        active: root.visible
    }

    Rectangle {
        id: box

        anchors.fill: parent
        radius: 10
        color: Theme.alarmPanel
        border.color: Theme.alarm
        border.width: 1.5
        clip: true

        Rectangle {
            width: 6
            height: parent.height
            color: Theme.alarm
        }
    }

    Column {
        id: column

        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: 20
        anchors.rightMargin: 14
        spacing: 3

        Text {
            width: parent.width
            visible: root.title.length > 0
            text: root.title
            color: Theme.alarmText
            font.family: Theme.sans
            font.pixelSize: 12
            font.weight: Font.ExtraBold
            font.letterSpacing: Theme.capsSpacing
            font.capitalization: Font.AllUppercase
        }

        Text {
            width: parent.width
            text: root.text
            wrapMode: Text.WordWrap
            color: "#FFF7F0"
            font.family: Theme.sans
            font.pixelSize: Theme.bodySize
            font.weight: Font.DemiBold
            font.features: Theme.figures
        }
    }
}
