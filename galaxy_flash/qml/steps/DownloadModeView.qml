pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import ".."
import "../components"

ColumnLayout {
    id: root

    objectName: "step6"
    spacing: 12

    readonly property string stepState: backend.stepStates[5] ?? "waiting"
    // the pause before step 6 starts is the only screen that offers the adb reboot
    // (Session.OPT_ADB_REBOOT; options are display strings, as in ActionBar)
    readonly property bool firstPause: (backend.options ?? []).includes("Reboot to Download mode with adb")

    StepHeader {
        Layout.fillWidth: true
        label: root.stepState === "done" ? qsTr("Phone is listening")
             : backend.busy ? qsTr("Waiting for the phone")
             : root.firstPause ? qsTr("Back up first") : qsTr("Action needed")
        tone: root.stepState === "done" ? "good" : backend.busy ? "" : "warn"
        title: qsTr("Download mode")
    }

    PhoneGlyph {
        Layout.alignment: Qt.AlignHCenter
        Layout.preferredWidth: 56
        Layout.preferredHeight: 102
        active: backend.busy
        mode: root.stepState === "done" ? "download" : backend.busy ? "booting" : "normal"
    }

    MessageBlock {
        Layout.fillWidth: true
        level: root.stepState
        text: backend.message
    }

    // How to get there on recent firmware: what the app does, and what only the owner can do.
    ColumnLayout {
        objectName: "maintenanceSteps"
        Layout.fillWidth: true
        visible: root.stepState !== "done"
        spacing: 3

        Caps {
            Layout.fillWidth: true
            Layout.bottomMargin: 2
            text: qsTr("Maintenance mode, then the buttons")
        }

        Repeater {
            model: [
                qsTr("Open Maintenance mode (button below, or Settings → Battery and device care)."),
                qsTr("On the phone: \"Create log\" off, turn it on. The phone restarts."),
                qsTr("Power off · hold VOL UP + VOL DOWN · plug in the cable · press VOL UP.")
            ]

            Text {
                required property string modelData
                required property int index

                Layout.fillWidth: true
                text: (index + 1) + "  " + modelData
                wrapMode: Text.WordWrap
                color: Theme.textSoft
                font.family: Theme.sans
                font.pixelSize: Theme.smallSize
                font.features: Theme.figures
            }
        }
    }

    Item { Layout.fillHeight: true }
}
