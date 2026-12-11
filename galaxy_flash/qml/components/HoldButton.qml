import QtQuick
import ".."

// Press and hold for holdMs to confirm; letting go, or sliding off, starts over.
// The hold is the sum of real time between ticks, each capped: a frozen app or a jumped
// clock cannot count as time spent holding.
Item {
    id: root

    property string text
    property string holdingText: qsTr("Keep holding")
    property int holdMs: Theme.holdMs
    property real progress: 0
    readonly property bool holding: ticker.running

    signal confirmed()

    property double lastTick: 0
    property real heldMs: 0
    property bool fired: false
    readonly property int maxTickMs: 50

    function begin() {
        if (!enabled || fired || ticker.running)
            return
        heldMs = 0
        lastTick = Date.now()
        ticker.start()
    }

    function reset() {
        ticker.stop()
        heldMs = 0
        progress = 0
        fired = false
    }

    implicitWidth: label.implicitWidth + 48
    implicitHeight: 54
    activeFocusOnTab: true
    opacity: enabled ? 1 : 0.45

    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.description: qsTr("Press and hold for %1 seconds").arg(holdMs / 1000)

    onEnabledChanged: if (!enabled) reset()
    onVisibleChanged: if (!visible) reset()
    onActiveFocusChanged: if (!activeFocus && !mouse.pressed) reset()

    Keys.onPressed: event => {
        if (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            if (!event.isAutoRepeat)
                root.begin()
            event.accepted = true
        }
    }
    Keys.onReleased: event => {
        if (!event.isAutoRepeat && (event.key === Qt.Key_Space || event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
            root.reset()
            event.accepted = true
        }
    }

    Timer {
        id: ticker

        interval: 16
        repeat: true
        onTriggered: {
            const now = Date.now()
            root.heldMs += Math.max(0, Math.min(now - root.lastTick, root.maxTickMs))
            root.lastTick = now
            const p = root.heldMs / root.holdMs
            if (p < 1) {
                root.progress = p
                return
            }
            stop()
            root.progress = 1
            root.fired = true
            root.confirmed()
        }
    }

    Attention {   // a still red halo; it pulses three times when the button appears
        anchors.fill: parent
        anchors.margins: -4
        radius: 14
        visible: root.enabled && !root.activeFocus
        active: root.visible && root.enabled
    }

    Rectangle {
        id: frame

        anchors.fill: parent
        radius: 10
        color: Qt.alpha(Theme.alarm, 0.16)
        border.color: Theme.alarm
        border.width: 2
    }

    Item {   // the fill that grows while holding
        width: root.width * root.progress
        height: root.height
        clip: true
        visible: root.progress > 0
        z: 1   // above the light label, so the dark copy shows over the fill

        Rectangle {
            width: root.width
            height: root.height
            radius: frame.radius
            color: Theme.alarm
        }

        Text {   // the same words in dark ink, only over the filled part
            x: label.x
            y: label.y
            text: label.text
            color: Theme.accentInk
            font: label.font
            Accessible.ignored: true
        }
    }

    Rectangle {   // keyboard focus
        anchors.fill: parent
        anchors.margins: -5
        visible: root.activeFocus
        radius: 15
        color: "transparent"
        border.color: Theme.text
        border.width: 2
    }

    Text {
        id: label

        anchors.centerIn: parent
        text: root.holding ? root.holdingText : root.text
        color: "#FFF7F0"
        font.family: Theme.sans
        font.pixelSize: 15
        font.weight: Font.ExtraBold
        font.letterSpacing: 0.6
    }

    MouseArea {
        id: mouse

        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onPressed: {
            root.forceActiveFocus()
            root.begin()
        }
        onReleased: root.reset()
        onCanceled: root.reset()
        onContainsMouseChanged: if (pressed && !containsMouse) root.reset()
    }
}
