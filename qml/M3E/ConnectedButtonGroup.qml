pragma ComponentBehavior: Bound
import QtQuick
import M3E

// Material 3 Expressive connected button group: segments sit 2 dp apart, the outer ends are round and the inner
// corners small; the selected segment becomes a full pill (the shape morphs with a spring).
Row {
    id: g
    property Scheme cs: Theme.scheme
    /// [{value, label, icon}]
    property var segments: []
    property string selected: ""
    property real h: 44
    property real pad: h >= 40 ? 36 : 24
    signal changed(string value)
    spacing: 2

    Repeater {
        model: g.segments
        delegate: Item {
            id: seg
            required property var modelData
            required property int index
            readonly property bool on: modelData.value === g.selected
            readonly property bool first: index === 0
            readonly property bool last: index === g.segments.length - 1
            property real t: on ? 1 : 0
            Behavior on t { NumberAnimation { duration: Theme.fastSpatial; easing.type: Easing.OutBack; easing.overshoot: Theme.fastOvershoot } }
            readonly property real outer: g.h / 2
            readonly property real inner: Math.max(0, Math.min(outer, Theme.sm + (outer - Theme.sm) * t))
            readonly property real c: Math.max(0, Math.min(1, t))
            readonly property color fg: Theme.mix(g.cs.fgSurfaceVariant, g.cs.fgPrimary, c)
            width: content.implicitWidth + g.pad
            activeFocusOnTab: true
            Accessible.role: Accessible.RadioButton
            Accessible.name: modelData.label
            Accessible.checked: on
            Keys.onPressed: (e) => {
                if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { g.changed(seg.modelData.value); e.accepted = true }
            }
            Rectangle {
                anchors.fill: parent; anchors.margins: -3
                radius: g.h / 2 + 3
                color: "transparent"; border.width: 3; border.color: g.cs.secondary
                visible: seg.activeFocus
            }
            height: g.h
            // a rectangle with different left and right radii: two halves
            Item {
                anchors.fill: parent
                clip: true
                Rectangle {
                    width: parent.width / 2 + seg.outer
                    height: parent.height
                    radius: seg.first ? seg.outer : seg.inner
                    color: Theme.mix(ma.containsMouse ? g.cs.surfaceContainerHighest : g.cs.surfaceContainerHigh, g.cs.primary, seg.c)
                }
                Rectangle {
                    x: parent.width / 2 - seg.outer
                    width: parent.width / 2 + seg.outer
                    height: parent.height
                    radius: seg.last ? seg.outer : seg.inner
                    color: Theme.mix(ma.containsMouse ? g.cs.surfaceContainerHighest : g.cs.surfaceContainerHigh, g.cs.primary, seg.c)
                }
                Rectangle {
                    x: seg.outer
                    width: parent.width - 2 * seg.outer
                    height: parent.height
                    color: Theme.mix(ma.containsMouse ? g.cs.surfaceContainerHighest : g.cs.surfaceContainerHigh, g.cs.primary, seg.c)
                    visible: width > 0
                }
            }
            Rectangle { // the state layer, in the segment's own shape
                anchors.fill: parent
                topLeftRadius: seg.first ? seg.outer : seg.inner
                bottomLeftRadius: topLeftRadius
                topRightRadius: seg.last ? seg.outer : seg.inner
                bottomRightRadius: topRightRadius
                color: seg.fg
                opacity: ma.pressed ? 0.12 : ma.containsMouse ? 0.08 : 0
            }
            Row {
                id: content
                anchors.centerIn: parent
                spacing: 8
                Icon {
                    visible: (seg.modelData.icon || "") !== ""
                    icon: seg.modelData.icon || ""
                    size: g.h >= 40 ? 20 : 18
                    color: seg.fg
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    text: seg.modelData.label
                    color: seg.fg
                    font.pixelSize: g.h >= 40 ? Theme.labelLarge : 13
                    font.weight: Font.DemiBold
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            MouseArea {
                id: ma
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: g.changed(seg.modelData.value)
            }
        }
    }
}
