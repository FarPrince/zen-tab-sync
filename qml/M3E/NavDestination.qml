import QtQuick
import M3E

// One destination of a navigation rail or bar: an icon in a pill-shaped indicator that grows in from the middle
// when selected, and a label under it. [badge] shows a small error dot.
Item {
    id: d
    property Scheme cs: Theme.scheme
    property string icon: ""
    property string label: ""
    property bool selected: false
    property bool badge: false
    signal clicked()
    implicitWidth: 80
    implicitHeight: 56
    activeFocusOnTab: true
    Accessible.role: Accessible.PageTab
    Accessible.name: label
    Accessible.selected: selected
    Keys.onPressed: (e) => { if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { d.clicked(); e.accepted = true } }

    Item {
        id: ind
        width: 56; height: 32
        anchors.horizontalCenter: parent.horizontalCenter
        y: 2
        Rectangle {
            anchors.centerIn: parent
            height: parent.height
            width: parent.width * (d.selected ? 1 : .35)
            radius: height / 2
            color: d.cs.secondaryContainer
            opacity: d.selected ? 1 : 0
            Behavior on width { NumberAnimation { duration: Theme.fastSpatial; easing.type: Easing.OutBack; easing.overshoot: Theme.fastOvershoot } }
            Behavior on opacity { NumberAnimation { duration: Theme.fastEffects } }
        }
        Rectangle {
            anchors.fill: parent; radius: height / 2
            color: d.cs.fgSurface
            opacity: area.pressed ? .12 : area.containsMouse ? .08 : 0
        }
        Rectangle {
            anchors.fill: parent; anchors.margins: -3; radius: height / 2 + 3
            color: "transparent"; border.width: 3; border.color: d.cs.secondary; visible: d.activeFocus
        }
        Icon {
            anchors.centerIn: parent
            icon: d.icon
            size: 24
            color: d.selected ? d.cs.fgSecondaryContainer : d.cs.fgSurfaceVariant
        }
        Rectangle {
            visible: d.badge
            width: 8; height: 8; radius: 4
            x: parent.width - 16; y: 2
            color: d.cs.error
        }
    }
    Text {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: ind.bottom
        anchors.topMargin: 4
        text: d.label
        color: d.selected ? d.cs.fgSurface : d.cs.fgSurfaceVariant
        font.pixelSize: 12
        font.weight: d.selected ? Font.Bold : Font.DemiBold
    }
    MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: d.clicked() }
}
