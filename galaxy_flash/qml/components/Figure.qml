import QtQuick
import ".."

// A reading: the figure with a smaller unit beside it, digits of one width.
Row {
    id: root

    property string value
    property string unit
    property real size: 30

    spacing: 1
    Accessible.role: Accessible.StaticText
    Accessible.name: value + unit

    Text {
        id: figure

        text: root.value
        color: Theme.text
        font.family: Theme.sans
        font.pixelSize: root.size
        font.weight: Font.DemiBold
        font.features: Theme.figures
        Accessible.ignored: true
    }

    Text {
        anchors.baseline: figure.baseline
        visible: root.unit.length > 0
        text: root.unit
        color: Theme.muted
        font.family: Theme.sans
        font.pixelSize: Math.round(root.size / 2)
        font.weight: Font.DemiBold
        Accessible.ignored: true
    }
}
