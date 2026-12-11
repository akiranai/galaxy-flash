pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Dialogs
import QtQuick.Layouts
import "components"

Window {
    id: window

    readonly property int step: Math.max(1, Math.min(8, backend.step))
    readonly property string stepState: backend.stepStates[step - 1] ?? "waiting"
    readonly property bool flashing: step === 7 && backend.busy
    readonly property list<string> stepNames: [
        qsTr("Tools"), qsTr("Phone"), qsTr("Update check"), qsTr("Download"),
        qsTr("Firmware checks"), qsTr("Download mode"), qsTr("Flash"), qsTr("First boot")
    ]
    readonly property list<string> stepViews: [
        "ToolsView", "PhoneView", "CheckView", "DownloadView",
        "VerifyView", "DownloadModeView", "FlashView", "BootView"
    ]

    width: 520
    height: 760
    minimumWidth: 420
    minimumHeight: 600
    visible: true
    title: "Galaxy Flash"
    color: Theme.bg

    onFlashingChanged: if (flashing) log.open = true   // odin4's output is the thing to watch
    onClosing: close => {
        close.accepted = backend.canClose()
        if (!close.accepted && window.step === 7)
            closeRefused.restart()
    }
    Component.onCompleted: backend.start()

    Sky {
        anchors.fill: parent
        // the sky may move only on the quiet screens: never while firmware is being
        // downloaded or checked, or while the phone is in Download mode or being written
        moving: [1, 2, 3, 8].includes(window.step)
        pointerX: pointer.hovered ? pointer.point.position.x / Math.max(1, window.width) * 2 - 1 : 0
        pointerY: pointer.hovered ? pointer.point.position.y / Math.max(1, window.height) * 2 - 1 : 0
    }

    Item {   // watches the pointer for the sky; takes no clicks
        anchors.fill: parent
        z: 10

        HoverHandler { id: pointer }
    }

    ColumnLayout {
        id: page

        // one phone-width column, centred when the window is tiled wide
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: Theme.pad - 4
        anchors.bottomMargin: 8
        width: Math.min(parent.width, Theme.maxWidth) - 2 * Theme.pad
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            Mark {
                Layout.alignment: Qt.AlignVCenter
                tone: window.stepState === "blocked" ? Theme.alarm
                    : window.stepState === "warn" ? Theme.warn : Theme.accent
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: -2

                Text {
                    text: "Galaxy Flash"
                    color: Theme.text
                    font.family: Theme.serif
                    font.pixelSize: Theme.brandSize
                    font.weight: Font.DemiBold
                    font.letterSpacing: 0.5
                    Accessible.role: Accessible.Heading
                }

                Caps {
                    Layout.fillWidth: true
                    text: qsTr("Step %1 of 8 · %2").arg(window.step).arg(window.stepNames[window.step - 1])
                }
            }
        }

        StepBar {
            Layout.fillWidth: true
            Layout.topMargin: 12
            stepStates: backend.stepStates
            current: window.step
        }

        Flickable {
            id: flick

            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: 12
            contentHeight: card.height
            boundsBehavior: Flickable.StopAtBounds
            clip: true

            Rectangle {
                id: card

                width: flick.width
                height: view.height + 30
                radius: Theme.cardRadius
                color: Theme.card
                border.color: cardHover.hovered ? Theme.edgeHover : Theme.cardEdge
                border.width: 1
                transform: Translate { id: rise }

                Behavior on border.color { ColorAnimation { duration: Theme.reduceMotion ? 0 : 300 } }

                HoverHandler { id: cardHover }

                Rectangle {   // the faint top highlight
                    x: card.radius
                    y: 1
                    width: card.width - 2 * card.radius
                    height: 1
                    color: Theme.sheen
                }

                Loader {
                    id: view

                    x: 20
                    y: 14
                    width: card.width - 40
                    source: "steps/%1.qml".arg(window.stepViews[window.step - 1])
                    onLoaded: if (!Theme.reduceMotion) pageIn.restart()
                }
            }

            // a page turn: the card fades in and rises a little, once
            ParallelAnimation {
                id: pageIn

                OpacityAnimator { target: card; from: 0; to: 1; duration: Theme.pageMs; easing.type: Easing.OutCubic }
                NumberAnimation { target: rise; property: "y"; from: 8; to: 0; duration: Theme.pageMs; easing.type: Easing.OutCubic }
            }

            Connections {
                target: view.item
                ignoreUnknownSignals: true

                function onPickFileRequested() {
                    fileDialog.open()
                }
            }
        }

        Notice {
            Layout.fillWidth: true
            Layout.topMargin: 10
            visible: closeRefused.running
            title: qsTr("Flashing")
            text: qsTr("Do not unplug. The window stays open until odin4 exits; if it goes silent, the message above says what to do.")
        }

        ActionBar {
            Layout.fillWidth: true
            Layout.fillHeight: false   // a layout would otherwise share the spare height
            Layout.topMargin: 14
            step: window.step
            stepState: window.stepState
            options: backend.options
            busy: backend.busy
            retryAllowed: backend.canRetry !== false
            holdToFlash: window.step === 7 && backend.awaitingFlash
            oneWayText: backend.target.oneWay
                        ? qsTr("One-way: bootloader %1 → %2, no going back")
                          .arg(backend.target.blFrom ?? "?").arg(backend.target.blTo ?? "?")
                        : ""
            primaryTaken: window.step === 7

            onAnswered: option => backend.answer(option)
            onPickFileRequested: fileDialog.open()
            onOpenBifrostRequested: backend.openBifrost()
            onRegionChosen: region => backend.setRegion(region)
            onRetryRequested: backend.retry()
            onCancelRequested: backend.cancel()
            onQuitRequested: window.close()
            onFlashConfirmed: backend.confirmFlash()
        }

        LogPanel {
            id: log

            objectName: "logPanel"
            Layout.fillWidth: true
            Layout.topMargin: 14
            lines: backend.logLines
        }
    }

    Timer {
        id: closeRefused

        interval: 5000
    }

    FileDialog {
        id: fileDialog

        title: qsTr("Firmware zip")
        nameFilters: [qsTr("Firmware (*.zip)"), qsTr("All files (*)")]
        onAccepted: backend.pickFile(selectedFile)
    }
}
