import QtQuick
import ".."

// Label on the left, value on the right, a thin line underneath. An optional chip
// before the label carries a state as a word and a colour together.
Item {
    id: root

    property string label
    property string value
    property color valueColor: Theme.text
    property string chip: ""
    property string chipTone: ""

    implicitWidth: 240
    implicitHeight: 34

    Accessible.role: Accessible.StaticText
    Accessible.name: (chip ? chip + ". " : "") + label + ": " + value

    Rectangle {
        id: pill

        anchors.verticalCenter: parent.verticalCenter
        visible: root.chip.length > 0
        width: visible ? pillText.implicitWidth + 18 : 0
        height: 22
        radius: 11
        color: Qt.alpha(Theme.toneColor(root.chipTone), 0.14)

        Text {
            id: pillText

            anchors.centerIn: parent
            text: root.chip
            color: Theme.toneText(root.chipTone)
            font.family: Theme.sans
            font.pixelSize: 12
            font.weight: Font.DemiBold
            Accessible.ignored: true
        }
    }

    Text {
        id: key

        anchors.left: pill.right
        anchors.leftMargin: pill.visible ? 10 : 0
        anchors.verticalCenter: parent.verticalCenter
        text: root.label
        color: Theme.muted
        font.family: Theme.sans
        font.pixelSize: Theme.bodySize
        Accessible.ignored: true
    }

    Text {
        anchors.left: key.right
        anchors.leftMargin: 16
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        horizontalAlignment: Text.AlignRight
        text: root.value
        elide: Text.ElideMiddle
        color: root.valueColor
        font.family: Theme.sans
        font.pixelSize: Theme.bodySize
        font.weight: Font.DemiBold
        font.features: Theme.figures
        Accessible.ignored: true
    }

    Rectangle {
        anchors.bottom: parent.bottom
        width: parent.width
        height: 1
        color: Theme.divider
    }
}
