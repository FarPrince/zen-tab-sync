import QtQuick
import M3E

// Material's snackbar: an inverse-surface bar that rises from the bottom, with an optional action and a close
// button, and leaves by itself after [timeout]. Call show(message, isError, actionLabel).
Rectangle {
    id: s
    property Scheme cs: Theme.scheme
    property string message: ""
    property bool isError: false
    property string actionLabel: ""
    property int timeout: 6000
    property bool shown: false
    signal action()
    function show(msg, err, act) {
        message = msg; isError = err; actionLabel = act || ""
        shown = true
        hide.restart()
    }
    width: Math.min(parent ? parent.width - 32 : 560, 560)
    height: Math.max(48, row.implicitHeight + 16)
    radius: Theme.xs + 4
    color: isError ? cs.errorContainer : cs.inverseSurface
    readonly property color fg: isError ? cs.fgErrorContainer : cs.fgInverseSurface
    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
    y: parent ? parent.height - (shown ? height + 16 : -8) : 0
    opacity: shown ? 1 : 0
    visible: opacity > 0
    Behavior on y { NumberAnimation { duration: Theme.spatial; easing.type: Easing.OutBack; easing.overshoot: Theme.overshoot } }
    Behavior on opacity { NumberAnimation { duration: Theme.effects } }
    Accessible.role: Accessible.AlertMessage
    Accessible.name: message
    Timer { id: hide; interval: s.timeout; onTriggered: s.shown = false }
    MouseArea { anchors.fill: parent; hoverEnabled: true; onContainsMouseChanged: containsMouse ? hide.stop() : hide.restart() }
    Row {
        id: row
        anchors.left: parent.left; anchors.leftMargin: 16
        anchors.right: parent.right; anchors.rightMargin: 4
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8
        Icon { icon: s.isError ? Icons.error : Icons.checkCircle; size: 20; color: s.isError ? s.cs.error : s.cs.inversePrimary; anchors.verticalCenter: parent.verticalCenter }
        Text {
            width: parent.width - 20 - 8 - (act.visible ? act.width + 8 : 0) - 40 - 8
            text: s.message; color: s.fg; wrapMode: Text.Wrap
            font.pixelSize: 14
            anchors.verticalCenter: parent.verticalCenter
        }
        PillButton {
            id: act
            visible: s.actionLabel !== ""
            cs: s.cs; kind: "text"; text: s.actionLabel
            fg: s.isError ? s.cs.error : s.cs.inversePrimary
            anchors.verticalCenter: parent.verticalCenter
            onClicked: { s.shown = false; s.action() }
        }
        IconButton {
            cs: s.cs; icon: Icons.close; iconSize: 20; tip: "Dismiss"
            fg: s.fg
            anchors.verticalCenter: parent.verticalCenter
            onClicked: s.shown = false
        }
    }
}
