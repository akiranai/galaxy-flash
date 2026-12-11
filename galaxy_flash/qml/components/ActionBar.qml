pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// The bottom of the window: one button per option the backend offers, plus Retry and
// Cancel when they apply. A few options need the window's help (a file dialog, a region
// code, quitting), so they are raised as their own signals instead of plain answers.
ColumnLayout {
    id: root

    property int step: 1
    property string stepState: "waiting"
    property var options: []
    property bool busy: false
    property bool primaryTaken: false   // the step view has its own primary control
    property bool holdToFlash: false    // the backend is waiting for the press-and-hold
    property string oneWayText: ""      // shown right above the hold, never scrolled away
    property bool regionOpen: false
    property bool retryAllowed: true    // false when the backend's last failure can't be retried

    readonly property var buttons: options.filter(o => kindOf(o) !== "link")
    readonly property var links: options.filter(o => kindOf(o) === "link")
    readonly property bool canRetry: stepState === "blocked" && !busy && retryAllowed
    readonly property bool canCancel: busy && step === 4

    signal answered(string option)
    signal pickFileRequested()
    signal openBifrostRequested()
    signal regionChosen(string region)
    signal retryRequested()
    signal cancelRequested()
    signal quitRequested()
    signal flashConfirmed()

    function kindOf(option: string): string {
        const o = option.trim().toLowerCase()
        if (o === "quit")
            return "quit"
        if (o === "pick a file")
            return "file"
        if (o === "open bifrost")
            return "bifrost"
        if (o === "try another region")
            return "region"
        if (o.startsWith("reinstall"))
            return "link"
        return "answer"
    }

    function choose(option: string) {
        switch (kindOf(option)) {
        case "quit": quitRequested(); break
        case "file": pickFileRequested(); break
        case "bifrost": openBifrostRequested(); break
        case "region": regionOpen = !regionOpen; break
        default: answered(option)
        }
    }

    function submitRegion() {
        const code = regionField.text.trim().toUpperCase()
        if (code.length < 2)
            return
        regionOpen = false
        regionChosen(code)
    }

    spacing: 10
    onStepChanged: regionOpen = false

    RowLayout {
        Layout.fillWidth: true
        visible: root.regionOpen
        spacing: 10

        Field {
            id: regionField

            Layout.fillWidth: true
            label: qsTr("Region code")
            placeholder: qsTr("Region code, e.g. DBT")
            onAccepted: root.submitRegion()
        }

        ActionButton {
            Layout.preferredHeight: regionField.implicitHeight
            kind: "ghost"
            text: qsTr("Check")
            onClicked: root.submitRegion()
        }
    }

    Notice {
        objectName: "oneWayNotice"
        Layout.fillWidth: true
        Layout.bottomMargin: 4
        visible: root.holdToFlash && root.oneWayText.length > 0
        title: qsTr("Point of no return")
        text: root.oneWayText
    }

    HoldButton {
        objectName: "holdToFlash"
        Layout.fillWidth: true
        visible: root.holdToFlash
        text: qsTr("Hold to flash")
        onConfirmed: root.flashConfirmed()
    }

    ActionButton {
        objectName: "retry"
        Layout.fillWidth: true
        visible: root.canRetry
        kind: root.buttons.length === 0 && !root.primaryTaken ? "primary" : "ghost"
        // at step 7 this only brings the hold back; it never starts a flash by itself
        text: root.step === 7 ? qsTr("Try again") : qsTr("Retry")
        onClicked: root.retryRequested()
    }

    Repeater {
        model: root.buttons

        ActionButton {
            required property string modelData
            required property int index
            readonly property bool primary: index === 0 && !root.primaryTaken
                                            && root.kindOf(modelData) === "answer"

            objectName: "option" + index
            Layout.fillWidth: true
            kind: primary ? "primary" : "ghost"
            text: modelData
            onClicked: root.choose(modelData)
        }
    }

    ActionButton {
        objectName: "cancel"
        Layout.fillWidth: true
        visible: root.canCancel
        kind: "ghost"
        text: qsTr("Cancel")
        onClicked: root.cancelRequested()
    }

    Repeater {
        model: root.links

        TextLink {
            required property string modelData

            Layout.alignment: Qt.AlignHCenter
            text: modelData
            onClicked: root.answered(modelData)
        }
    }
}
