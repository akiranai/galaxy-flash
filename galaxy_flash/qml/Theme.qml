pragma Singleton
import QtCore
import QtQuick

// The moonlit house style: night blues, one warm gold accent, ivory text.
// Values are copied from the house-style tokens; the mixes are worked out once here.
QtObject {
    id: theme

    // surfaces
    readonly property color bg: "#0B0E20"
    readonly property color bgGlow: "#8476E6"
    readonly property color bgGlow2: "#E59AAE"
    readonly property color panel: "#171B38"
    readonly property color card: Qt.alpha(panel, 0.66)
    readonly property color cardEdge: Qt.alpha(c2, 0.10)
    readonly property color divider: Qt.alpha(c2, 0.08)
    readonly property color line: Qt.alpha(c2, 0.14)
    readonly property color edgeHover: Qt.alpha(accent, 0.32)
    readonly property color sheen: Qt.rgba(1, 1, 1, 0.04)
    readonly property color tile: Qt.rgba(1, 1, 1, 0.035)
    readonly property color track: Qt.rgba(1, 1, 1, 0.07)

    // text
    readonly property color text: "#F1EADB"
    readonly property color muted: "#A5A9C6"
    readonly property color label: "#8E93B5"
    readonly property color textSoft: "#CFD1E6"

    // accent
    readonly property color accent: "#E3B866"
    readonly property color accentText: "#F4DBA6"
    readonly property color accentInk: "#1A1530"

    // states: good, worth a look, stop
    readonly property color c2: "#A9A6FF"
    readonly property color good: "#6FD6B0"
    readonly property color goodText: "#8FE3C4"
    readonly property color rose: "#E59AAE"
    readonly property color warn: "#f2a65a"
    readonly property color alarm: "#f2646a"
    readonly property color alarmText: "#ff8f93"
    readonly property color alarmPanel: "#2a1626"   // a warning box: the panel warmed with red

    // fonts: bundled (assets/fonts), with the house fallbacks when a file is missing
    readonly property var families: Qt.fontFamilies()
    function firstOf(names: list<string>, fallback: string): string {
        for (const name of names)
            if (families.includes(name))
                return name
        return fallback
    }
    readonly property string serif: firstOf(["Cormorant Garamond", "Cormorant", "DM Serif Display", "Georgia"], "serif")
    readonly property string sans: firstOf(["Manrope", "DM Sans"], Qt.application.font.family)
    readonly property string mono: "monospace"
    readonly property var figures: ({ "tnum": 1, "lnum": 1 })   // digits of one width, on the line

    readonly property int titleSize: 34
    readonly property int brandSize: 26
    readonly property int bodySize: 14
    readonly property int smallSize: 13
    readonly property int capsSize: 11
    readonly property real capsSpacing: 1.5
    readonly property int monoSize: 12

    // layout
    readonly property int pad: 22
    readonly property int maxWidth: 620
    readonly property int cardRadius: 18
    readonly property int controlRadius: 8
    readonly property int buttonHeight: 46

    // motion: one curve, short, and all of it off with Reduce motion
    readonly property bool reduceMotion: look.reduceMotion
    readonly property int quick: reduceMotion ? 0 : 200
    readonly property int pageMs: 200
    readonly property int sweepMs: 900
    readonly property int holdMs: 2000

    function setReduceMotion(on: bool) {
        look.reduceMotion = on
    }

    readonly property Settings look: Settings {
        property bool reduceMotion: false

        location: StandardPaths.writableLocation(StandardPaths.AppConfigLocation) + "/look.ini"
    }

    function toneColor(tone: string): color {
        switch (tone) {
        case "good": return good
        case "accent": return accent
        case "warn": return warn
        case "alarm": return alarm
        default: return label
        }
    }
    function toneText(tone: string): color {
        switch (tone) {
        case "good": return goodText
        case "accent": return accentText
        case "warn": return warn
        case "alarm": return alarmText
        default: return label
        }
    }
    // a step-bar segment
    function stateColor(state: string): color {
        switch (state) {
        case "done": return good
        case "running": return accent
        case "warn": return warn
        case "blocked": return alarm
        default: return track
        }
    }
    // a finding: ok | warn | anything else stops the step
    function levelTone(level: string): string {
        return level === "ok" ? "good" : level === "warn" ? "warn" : "alarm"
    }
}
