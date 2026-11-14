import QtQuick
import M3E

// A small status chip. tone: "plain" (outlined), "success", "error". [pulse] makes a dot breathe instead of an icon.
Rectangle {
    id: c
    property Scheme cs: Theme.scheme
    property string icon: ""
    property string text: ""
    property string tone: "plain"
    property bool pulse: false
    readonly property color fg: tone === "success" ? cs.fgSuccessContainer : tone === "error" ? cs.fgErrorContainer : cs.fgSurfaceVariant
    implicitHeight: 32
    implicitWidth: row.implicitWidth + (icon !== "" || pulse ? 20 : 24)
    radius: Theme.sm
    color: tone === "success" ? cs.successContainer : tone === "error" ? cs.errorContainer : "transparent"
    border.width: tone === "plain" ? 1 : 0
    border.color: cs.outlineVariant
    Behavior on color { ColorAnimation { duration: Theme.effects } }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 6
        Item {
            visible: c.pulse
            width: 18; height: 18
            anchors.verticalCenter: parent.verticalCenter
            Rectangle {
                anchors.centerIn: parent
                width: 8; height: 8; radius: 4
                color: c.cs.error
                SequentialAnimation on scale {
                    running: c.pulse && c.visible; loops: Animation.Infinite
                    NumberAnimation { from: 1; to: 1.5; duration: 700; easing.type: Easing.InOutSine }
                    NumberAnimation { from: 1.5; to: 1; duration: 700; easing.type: Easing.InOutSine }
                }
            }
        }
        Icon { visible: c.icon !== "" && !c.pulse; icon: c.icon; size: 18; color: c.fg; anchors.verticalCenter: parent.verticalCenter }
        Text { text: c.text; color: c.fg; font.pixelSize: 13; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
    }
}
