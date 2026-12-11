import QtQuick
import ".."

// A small caps label over the serif title of the step.
Column {
    id: root

    property string label
    property string title
    property string tone: ""   // colours the label: good | accent | warn | alarm

    spacing: 2

    Caps {
        width: root.width
        text: root.label
        tone: root.tone
    }

    Text {
        width: root.width
        text: root.title
        color: Theme.text
        font.family: Theme.serif
        font.pixelSize: Theme.titleSize
        font.weight: Font.DemiBold
        font.features: Theme.figures
        fontSizeMode: Text.HorizontalFit
        minimumPixelSize: 20

        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
}
