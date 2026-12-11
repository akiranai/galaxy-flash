import QtQuick
import QtQuick.Layouts
import "../components"

ColumnLayout {
    id: root

    objectName: "step1"
    spacing: 12

    readonly property string stepState: backend.stepStates[0] ?? "waiting"

    StepHeader {
        Layout.fillWidth: true
        label: root.stepState === "blocked" ? qsTr("Something is missing")
             : root.stepState === "done" ? qsTr("All systems go") : qsTr("System check")
        tone: root.stepState === "blocked" ? "alarm" : root.stepState === "done" ? "good" : ""
        title: qsTr("Tools")
    }

    FindingList {
        Layout.fillWidth: true
        findings: backend.findings
    }

    MessageBlock {
        Layout.fillWidth: true
        Layout.topMargin: 4
        level: root.stepState
        text: backend.message
    }

    Item { Layout.fillHeight: true }
}
