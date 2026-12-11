import QtQuick
import QtQuick.Layouts
import "components"

// Shown by a second instance (main.py): the first one may be flashing, so this one only says so.
Window {
    id: window

    width: 440
    height: 240
    visible: true
    title: "Galaxy Flash"
    color: Theme.bg

    Sky {
        anchors.fill: parent
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.pad
        spacing: 16

        Rectangle {
            Layout.fillWidth: true
            implicitHeight: message.implicitHeight + 32
            radius: Theme.cardRadius
            color: Theme.card
            border.color: Theme.warn
            border.width: 1

            Text {
                id: message

                objectName: "alreadyRunningText"
                anchors.fill: parent
                anchors.margins: 16
                wrapMode: Text.WordWrap
                color: Theme.text
                font.family: Theme.sans
                font.pixelSize: Theme.bodySize
                lineHeight: 1.3
                text: qsTr("Galaxy Flash is already running, or an odin4 it started is still flashing; "
                           + "wait for it to end. A second one could disturb a flash in progress.")
            }
        }

        Item { Layout.fillHeight: true }

        ActionButton {
            Layout.alignment: Qt.AlignRight
            text: qsTr("Close")
            kind: "ghost"
            onClicked: Qt.quit()
        }
    }
}
