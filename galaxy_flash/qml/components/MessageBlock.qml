import QtQuick
import ".."

// What the backend says about the step. Selectable, so a fix command can be copied.
// A stop is bold with a red bar beside it; something worth a look has an amber bar.
TextEdit {
    id: root

    property string level: ""
    property bool strong: false   // bold without a bar: "do not unplug" while writing
    readonly property bool marked: level === "blocked" || level === "warn"

    visible: text.length > 0
    readOnly: true
    selectByMouse: true
    wrapMode: TextEdit.Wrap
    textFormat: TextEdit.PlainText
    leftPadding: marked ? 14 : 0
    color: level === "blocked" || strong ? Theme.text : Theme.textSoft
    selectionColor: Theme.accent
    selectedTextColor: Theme.accentInk
    font.family: Theme.sans
    font.pixelSize: Theme.bodySize
    font.weight: level === "blocked" || strong ? Font.DemiBold : Font.Normal

    Accessible.role: Accessible.StaticText
    Accessible.name: text

    Rectangle {
        visible: root.marked
        width: 4
        height: parent.height
        radius: 2
        color: root.level === "blocked" ? Theme.alarm : Theme.warn
    }
}
