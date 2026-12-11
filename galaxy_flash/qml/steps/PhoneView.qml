import QtQuick
import QtQuick.Layouts
import ".."
import "../components"
import "../format.js" as Fmt

ColumnLayout {
    id: root

    objectName: "step2"
    spacing: 14

    readonly property var phone: backend.phone
    readonly property bool known: !!phone.model
    property bool manual: false

    function submit() {
        if (modelField.text.trim() && regionField.text.trim() && apField.text.trim())
            backend.setManualPhone(modelField.text.trim().toUpperCase(),
                                   regionField.text.trim().toUpperCase(),
                                   apField.text.trim().toUpperCase())
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 18

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignTop
            spacing: 14

            StepHeader {
                Layout.fillWidth: true
                label: root.known ? qsTr("Phone linked") : qsTr("Waiting for USB")
                tone: root.known ? "good" : ""
                title: root.known ? root.phone.model : qsTr("Connect phone")
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0
                visible: root.known

                DataRow { Layout.fillWidth: true; label: qsTr("Build"); value: Fmt.or(root.phone.ap) }
                DataRow {
                    Layout.fillWidth: true
                    label: qsTr("Region")
                    value: Fmt.or(root.phone.region) + (root.phone.csc_family ? " · " + root.phone.csc_family : "")
                }
            }
        }

        PhoneGlyph {
            Layout.alignment: Qt.AlignTop
            mode: root.known ? "normal" : "booting"
            active: backend.busy
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.topMargin: -14
        spacing: 0
        visible: root.known

        DataRow { Layout.fillWidth: true; label: qsTr("Android"); value: Fmt.or(root.phone.android) }
        DataRow { Layout.fillWidth: true; label: qsTr("Security patch"); value: Fmt.or(root.phone.patch) }
        DataRow {
            Layout.fillWidth: true
            label: qsTr("Battery")
            value: root.phone.battery === undefined || root.phone.battery === null ? "—" : root.phone.battery + "%"
            valueColor: typeof root.phone.battery === "number" && root.phone.battery < 50 ? Theme.alarmText : Theme.goodText
        }
    }

    MessageBlock {
        Layout.fillWidth: true
        level: backend.stepStates[1] ?? ""
        text: backend.message
    }

    TextLink {
        visible: !root.known && !root.manual
        text: qsTr("No adb? Enter the details by hand")
        onClicked: root.manual = true
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: root.manual && !root.known
        spacing: 8

        Field { id: modelField; Layout.fillWidth: true; placeholder: qsTr("Model, e.g. SM-S998B"); onAccepted: root.submit() }
        Field { id: regionField; Layout.fillWidth: true; placeholder: qsTr("Region, e.g. DBT"); onAccepted: root.submit() }
        Field { id: apField; Layout.fillWidth: true; placeholder: qsTr("Current build (AP), dial *#1234#"); onAccepted: root.submit() }

        ActionButton {
            Layout.fillWidth: true
            kind: "ghost"
            text: qsTr("Use these")
            onClicked: root.submit()
        }
    }

    Item { Layout.fillHeight: true }
}
