import QtQuick
import QtQuick.Layouts
import "../components"
import "../format.js" as Fmt

ColumnLayout {
    id: root

    objectName: "step3"
    spacing: 14

    readonly property var phone: backend.phone
    readonly property var latest: backend.latest
    readonly property bool known: !!latest.ap
    readonly property bool same: known && latest.ap === phone.ap

    RowLayout {
        Layout.fillWidth: true
        spacing: 18

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            spacing: 14

            StepHeader {
                Layout.fillWidth: true
                label: !root.known ? (backend.busy ? qsTr("Asking Samsung") : qsTr("No answer"))
                     : root.same ? qsTr("Up to date") : qsTr("Update detected")
                tone: !root.known ? (backend.busy ? "" : "warn") : root.same ? "good" : "accent"
                title: root.latest.android ? qsTr("Android %1").arg(root.latest.android)
                     : root.known ? root.latest.ap : qsTr("Scanning")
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
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.topMargin: -14
        spacing: 0

        DataRow { Layout.fillWidth: true; label: qsTr("Target"); value: Fmt.or(root.latest.ap) }
        DataRow {
            Layout.fillWidth: true
            label: qsTr("Android")
            value: root.latest.android && root.phone.android && root.latest.android !== root.phone.android
                   ? root.phone.android + " → " + root.latest.android : Fmt.or(root.latest.android ?? root.phone.android)
        }
        DataRow {
            Layout.fillWidth: true
            label: qsTr("Region")
            // the CSC family is what the firmware must match; unknown for a phone entered by hand
            value: root.phone.region && root.phone.csc_family
                   ? root.phone.region + " / " + root.phone.csc_family : Fmt.or(root.phone.region)
        }
        DataRow {
            Layout.fillWidth: true
            label: qsTr("Battery")
            value: root.phone.battery === undefined || root.phone.battery === null ? "—" : root.phone.battery + "%"
        }
    }

    FindingList {
        Layout.fillWidth: true
        findings: backend.findings
    }

    MessageBlock {
        Layout.fillWidth: true
        level: backend.stepStates[2] ?? ""
        text: backend.message
    }

    Item { Layout.fillHeight: true }
}
