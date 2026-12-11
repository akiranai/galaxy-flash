import QtQuick
import QtQuick.Layouts
import ".."
import "../components"
import "../format.js" as Fmt

ColumnLayout {
    id: root

    objectName: "step4"
    spacing: 12

    readonly property var progress: backend.progress
    readonly property real fraction: Fmt.fraction(progress)
    readonly property bool hasTotal: Number(progress.total ?? 0) > 0

    signal pickFileRequested()

    StepHeader {
        Layout.fillWidth: true
        label: backend.stepStates[3] === "done" ? qsTr("Firmware ready")
             : backend.busy ? qsTr("Incoming") : qsTr("Download")
        tone: backend.stepStates[3] === "done" ? "good" : ""
        title: Fmt.or(backend.latest.ap, qsTr("Firmware"))
    }

    Dial {
        Layout.alignment: Qt.AlignHCenter
        Layout.preferredWidth: 216
        Layout.preferredHeight: 216
        value: root.fraction
        spinning: backend.busy && !root.hasTotal

        Figure {
            anchors.centerIn: parent
            anchors.verticalCenterOffset: -10
            value: root.hasTotal ? String(Math.floor(root.fraction * 100)) : "—"
            unit: root.hasTotal ? "%" : ""
            size: 44
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: 30
            text: qsTr("%1 / %2 GB").arg(Fmt.gb(root.progress.done ?? 0)).arg(Fmt.gb(root.progress.total ?? 0))
            color: Theme.muted
            font.family: Theme.sans
            font.pixelSize: Theme.smallSize
            font.features: Theme.figures
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 0

        DataRow { Layout.fillWidth: true; label: qsTr("Speed"); value: Fmt.speed(root.progress.speed) }
        DataRow { Layout.fillWidth: true; label: qsTr("Time left"); value: Fmt.eta(root.progress.eta) }
        DataRow {
            Layout.fillWidth: true
            visible: !!root.progress.label
            label: qsTr("Now")
            value: Fmt.or(root.progress.label)
        }
    }

    MessageBlock {
        Layout.fillWidth: true
        level: backend.stepStates[3] ?? ""
        text: backend.message
    }

    TextLink {
        Layout.alignment: Qt.AlignHCenter
        visible: backend.stepStates[3] !== "done"
        text: qsTr("Use a file I already have")
        onClicked: root.pickFileRequested()
    }

    Item { Layout.fillHeight: true }
}
