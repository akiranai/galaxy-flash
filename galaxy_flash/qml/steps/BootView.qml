import QtQuick
import QtQuick.Layouts
import "../components"
import "../format.js" as Fmt

ColumnLayout {
    id: root

    objectName: "step8"
    spacing: 14

    readonly property var phone: backend.phone
    readonly property string stepState: backend.stepStates[7] ?? "waiting"
    readonly property bool done: stepState === "done"

    RowLayout {
        Layout.fillWidth: true
        spacing: 18

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            spacing: 14

            StepHeader {
                Layout.fillWidth: true
                label: root.done ? qsTr("Update complete")
                     : backend.busy ? qsTr("First boot · can take 15 min") : qsTr("Check the phone")
                tone: root.done ? "good" : backend.busy ? "" : "warn"
                title: root.done && root.phone.android ? qsTr("Android %1").arg(root.phone.android)
                     : root.done ? qsTr("Done") : qsTr("Booting")
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0
                visible: root.done

                DataRow { Layout.fillWidth: true; label: qsTr("Device"); value: Fmt.or(root.phone.model) }
                DataRow { Layout.fillWidth: true; label: qsTr("Build"); value: Fmt.or(root.phone.ap) }
            }
        }

        PhoneGlyph {
            Layout.alignment: Qt.AlignTop
            mode: root.done ? "normal" : "booting"
            active: backend.busy
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.topMargin: -14
        spacing: 0
        visible: root.done

        DataRow { Layout.fillWidth: true; label: qsTr("Android"); value: Fmt.or(root.phone.android) }
        DataRow { Layout.fillWidth: true; label: qsTr("Security patch"); value: Fmt.or(root.phone.patch) }
    }

    MessageBlock {
        Layout.fillWidth: true
        level: root.stepState
        text: backend.message
    }

    Item { Layout.fillHeight: true }
}
