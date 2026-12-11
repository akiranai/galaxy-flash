import QtQuick
import ".."

// A small label in spaced capitals. The capitals are styling: the text itself is sentence case.
Text {
    property string tone: ""   // "" | good | accent | warn | alarm

    color: Theme.toneText(tone)
    elide: Text.ElideRight
    font.family: Theme.sans
    font.pixelSize: Theme.capsSize
    font.weight: Font.Bold
    font.letterSpacing: Theme.capsSpacing
    font.capitalization: Font.AllUppercase
}
