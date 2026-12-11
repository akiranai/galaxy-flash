pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import ".."
import "../components"
import "../format.js" as Fmt

ColumnLayout {
    id: root

    objectName: "step7"
    spacing: 12

    readonly property var phone: backend.phone
    readonly property var target: backend.target   // the parts actually being flashed
    readonly property string stepState: backend.stepStates[6] ?? "waiting"
    readonly property bool flashing: backend.busy
    readonly property var progress: backend.progress
    // while odin4 runs, and after it stopped (where it got to); not while waiting for the hold
    readonly property bool hasProgress: !!root.progress.stage

    RowLayout {
        Layout.fillWidth: true
        spacing: 18

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            spacing: 14

            StepHeader {
                Layout.fillWidth: true
                label: root.flashing ? qsTr("Writing · do not unplug")
                     : root.stepState === "blocked" ? qsTr("Flash failed")
                     : root.stepState === "done" ? qsTr("Written") : qsTr("Ready to flash")
                tone: root.flashing || root.stepState === "blocked" ? "alarm"
                    : root.stepState === "done" ? "good" : "accent"
                title: root.flashing ? qsTr("Flashing") : qsTr("Flash")
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0

                DataRow { Layout.fillWidth: true; label: qsTr("Device"); value: Fmt.or(root.phone.model) }
                DataRow { Layout.fillWidth: true; label: qsTr("Current"); value: Fmt.or(root.phone.ap) }
            }
        }

        PhoneGlyph {
            Layout.alignment: Qt.AlignTop
            mode: root.flashing ? "flashing" : "download"
            fill: Fmt.fraction(backend.progress)
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.topMargin: -12
        spacing: 0

        DataRow { Layout.fillWidth: true; label: qsTr("New"); value: Fmt.or(root.target.build) }
        DataRow {
            Layout.fillWidth: true
            label: qsTr("Android")
            value: Fmt.or(root.phone.android) + " → " + Fmt.or(root.target.android)
        }
        DataRow {
            Layout.fillWidth: true
            label: qsTr("Bootloader")
            value: Fmt.or(root.target.blFrom, "?") + " → " + Fmt.or(root.target.blTo, "?")
                   + (root.target.oneWay ? qsTr(" · one-way") : "")
            valueColor: root.target.oneWay ? Theme.alarmText : Theme.goodText
        }
        DataRow { Layout.fillWidth: true; label: qsTr("Data"); value: qsTr("Kept (HOME_CSC)"); valueColor: Theme.goodText }
    }

    ColumnLayout {
        objectName: "flashProgress"
        Layout.fillWidth: true
        spacing: 8
        visible: root.hasProgress

        RowLayout {
            Layout.fillWidth: true
            spacing: 14

            Text {
                Layout.alignment: Qt.AlignBottom
                text: Math.round(Fmt.fraction(root.progress) * 100) + "%"  // odin4 percents are whole
                color: Theme.text
                font.family: Theme.sans
                font.pixelSize: 30
                font.weight: Font.DemiBold
                font.features: Theme.figures
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignBottom
                spacing: 2

                Caps {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    text: Fmt.or(root.progress.stageText)
                }

                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                    text: Fmt.or(root.progress.image)
                    elide: Text.ElideMiddle
                    color: Theme.accentText
                    font.family: Theme.sans
                    font.pixelSize: Theme.bodySize
                    font.weight: Font.DemiBold
                }
            }
        }

        Meter {
            objectName: "flashBar"
            Layout.fillWidth: true
            value: Fmt.fraction(root.progress)
        }

        RowLayout {
            Layout.fillWidth: true

            Text {
                text: qsTr("Elapsed %1").arg(Fmt.duration(root.progress.elapsed))
                color: Theme.muted
                font.family: Theme.sans
                font.pixelSize: Theme.smallSize
                font.features: Theme.figures
            }

            Item { Layout.fillWidth: true }

            Text {
                readonly property int count: Number(root.progress.written ?? 0)  // finished images

                text: count === 1 ? qsTr("1 image written") : qsTr("%1 images written").arg(count)
                color: Theme.muted
                font.family: Theme.sans
                font.pixelSize: Theme.smallSize
                font.features: Theme.figures
            }
        }
    }

    ColumnLayout {
        objectName: "flashFiles"
        Layout.fillWidth: true
        spacing: 2
        visible: files.count > 0 && !root.hasProgress

        Caps {
            Layout.bottomMargin: 2
            text: qsTr("Files")
        }

        Repeater {
            id: files

            model: root.target.files ?? []

            Text {
                required property string modelData

                Layout.fillWidth: true
                text: modelData
                elide: Text.ElideMiddle
                color: Theme.muted
                font.family: Theme.mono
                font.pixelSize: Theme.monoSize
            }
        }
    }

    MessageBlock {
        Layout.fillWidth: true
        level: root.stepState
        strong: root.flashing
        text: backend.message
    }

    Item { Layout.fillHeight: true }
}
