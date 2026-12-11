pragma ComponentBehavior: Bound
import QtQuick
import ".."

// One line per finding: a state chip, the key, and what was found.
Column {
    id: root

    property var findings: []

    spacing: 0
    visible: findings.length > 0

    Repeater {
        model: root.findings

        DataRow {
            required property var modelData
            readonly property string level: String(modelData?.level ?? "ok")

            width: root.width
            chip: level === "ok" ? qsTr("OK") : level === "warn" ? qsTr("Check") : qsTr("Stop")
            chipTone: Theme.levelTone(level)
            label: String(modelData?.key ?? "")
            value: String(modelData?.message ?? "")
            valueColor: level === "ok" ? Theme.text : Theme.toneText(chipTone)
        }
    }
}
