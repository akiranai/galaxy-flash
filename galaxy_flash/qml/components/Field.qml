import QtQuick
import ".."

// One-line text entry in the house style.
Rectangle {
    id: root

    property alias text: input.text
    property string placeholder
    property string label
    property bool upper: true

    signal accepted()

    implicitWidth: 200
    implicitHeight: 40
    radius: Theme.controlRadius
    color: Theme.panel
    border.color: input.activeFocus ? Theme.accent : Theme.line
    border.width: 1

    Text {
        anchors.fill: input
        verticalAlignment: Text.AlignVCenter
        visible: input.text.length === 0
        text: root.placeholder
        elide: Text.ElideRight
        color: Theme.label
        font.family: Theme.sans
        font.pixelSize: Theme.bodySize
        Accessible.ignored: true
    }

    TextInput {
        id: input

        anchors.fill: parent
        anchors.leftMargin: 12
        anchors.rightMargin: 12
        verticalAlignment: TextInput.AlignVCenter
        clip: true
        color: Theme.text
        selectionColor: Theme.accent
        selectedTextColor: Theme.accentInk
        selectByMouse: true
        activeFocusOnTab: true
        maximumLength: 32
        inputMethodHints: Qt.ImhNoPredictiveText | (root.upper ? Qt.ImhUppercaseOnly : Qt.ImhNone)
        font.family: Theme.sans
        font.pixelSize: Theme.bodySize
        font.features: Theme.figures
        font.capitalization: root.upper ? Font.AllUppercase : Font.MixedCase
        onAccepted: root.accepted()

        Accessible.role: Accessible.EditableText
        Accessible.name: root.label || root.placeholder
    }
}
