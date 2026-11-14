import QtQuick
import M3E

// Buttons are pills that squash into rounded squares while pressed. kind: filled, tonal, outlined, text.
// size: "md" (40 dp) or "lg" (56 dp, for a screen's main action). [bg] and [fg] can be set to recolor one
// (a filled button on an error or success surface). Space and Enter press it when it has keyboard focus.
Item {
    id: b
    property Scheme cs: Theme.scheme
    property string kind: "filled"
    property string size: "md"
    property string icon: ""
    property string text: ""
    property bool enabled_: true
    readonly property bool large: size === "lg"
    property real h: large ? 56 : 40
    property color bg: !enabled_ && kind !== "text" && kind !== "outlined" ? Theme.alpha(cs.fgSurface, .12)
                     : kind === "filled" ? cs.primary : kind === "tonal" ? cs.secondaryContainer : "transparent"
    property color fg: !enabled_ ? Theme.alpha(cs.fgSurface, .38)
                     : kind === "filled" ? cs.fgPrimary : kind === "tonal" ? cs.fgSecondaryContainer
                     : kind === "outlined" ? cs.fgSurfaceVariant : cs.primary
    signal clicked()
    implicitHeight: h
    implicitWidth: row.implicitWidth + (kind === "text" ? 24 : large ? 52 : 36)
    activeFocusOnTab: enabled_
    Accessible.role: Accessible.Button
    Accessible.name: text
    Accessible.onPressAction: if (enabled_) clicked()
    Keys.onPressed: (e) => {
        if (enabled_ && (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter)) { b.clicked(); e.accepted = true }
    }

    Rectangle {
        id: bgRect
        anchors.fill: parent
        radius: area.pressed ? (b.large ? Theme.lg : Theme.md) : height / 2
        color: b.bg
        border.width: b.kind === "outlined" ? 1 : 0
        border.color: b.cs.outlineVariant
        Behavior on radius { NumberAnimation { duration: Theme.fastSpatial; easing.type: Easing.OutBack; easing.overshoot: Theme.fastOvershoot } }
        Behavior on color { ColorAnimation { duration: Theme.effects } }
        StateLayer { tint: b.fg; hovered: area.containsMouse && b.enabled_; pressed: area.pressed }
    }
    Rectangle { // focus ring
        anchors.fill: parent; anchors.margins: -4
        radius: height / 2
        color: "transparent"
        border.width: 3
        border.color: b.cs.secondary
        visible: b.activeFocus && b.enabled_
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: b.large ? 10 : 8
        Icon {
            visible: b.icon !== ""
            icon: b.icon
            size: b.large ? 24 : 20
            color: b.fg
            anchors.verticalCenter: parent.verticalCenter
        }
        Text {
            text: b.text
            color: b.fg
            font.pixelSize: b.large ? 16 : 14
            font.weight: Font.Bold
            anchors.verticalCenter: parent.verticalCenter
        }
    }
    MouseArea {
        id: area
        anchors.fill: parent
        hoverEnabled: true
        enabled: b.enabled_
        cursorShape: Qt.PointingHandCursor
        onClicked: { b.forceActiveFocus(Qt.MouseFocusReason); b.clicked() }
    }
}
