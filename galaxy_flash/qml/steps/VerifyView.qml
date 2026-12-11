import QtQuick
import QtQuick.Layouts
import ".."
import "../components"
import "../format.js" as Fmt

ColumnLayout {
    id: root

    objectName: "step5"
    spacing: 14

    readonly property var progress: backend.progress
    readonly property real fraction: Fmt.fraction(progress)
    readonly property bool hasTotal: Number(progress.total ?? 0) > 0
    readonly property string stepState: backend.stepStates[4] ?? "waiting"

    StepHeader {
        Layout.fillWidth: true
        label: root.stepState === "blocked" ? qsTr("Refused")
             : root.stepState === "done" ? qsTr("Verified") : qsTr("Integrity")
        tone: root.stepState === "blocked" ? "alarm" : root.stepState === "done" ? "good" : ""
        title: qsTr("Firmware checks")
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 18
        visible: backend.busy || root.hasTotal

        Dial {
            Layout.preferredWidth: 112
            Layout.preferredHeight: 112
            thickness: 6
            value: root.fraction
            spinning: backend.busy && !root.hasTotal

            Figure {
                anchors.centerIn: parent
                visible: root.hasTotal
                value: String(Math.floor(root.fraction * 100))
                unit: "%"
                size: 22
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6

            Text {
                Layout.fillWidth: true
                text: Fmt.or(root.progress.label, qsTr("Working"))
                elide: Text.ElideRight
                color: Theme.accentText
                font.family: Theme.sans
                font.pixelSize: Theme.bodySize
                font.weight: Font.DemiBold
            }

            Text {
                Layout.fillWidth: true
                visible: root.hasTotal
                text: qsTr("%1 / %2 GB").arg(Fmt.gb(root.progress.done ?? 0)).arg(Fmt.gb(root.progress.total ?? 0))
                color: Theme.muted
                font.family: Theme.sans
                font.pixelSize: Theme.smallSize
                font.features: Theme.figures
            }
        }
    }

    FindingList {
        Layout.fillWidth: true
        findings: backend.findings
    }

    MessageBlock {
        Layout.fillWidth: true
        level: root.stepState
        text: backend.message
    }

    Item { Layout.fillHeight: true }
}
