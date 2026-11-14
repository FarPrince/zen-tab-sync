import QtQuick
import QtQuick.Templates as T
import M3E

// Material's basic dialog: a hero icon, a headline, body content and actions on a surface-container-high card with
// extra-large corners. It scales in from 0.92 with a spring over a 32% scrim. Esc or a click on the scrim cancels.
T.Dialog {
    id: d
    property Scheme cs: Theme.scheme
    property string icon: ""
    property string headline: ""
    property string okText: "OK"
    property string okIcon: ""
    default property alias body: content.data
    modal: true
    focus: true
    anchors.centerIn: parent
    width: Math.min(parent ? parent.width - 48 : 480, 480)
    padding: 24
    closePolicy: T.Popup.CloseOnEscape | T.Popup.CloseOnPressOutside

    T.Overlay.modal: Rectangle {
        color: Theme.alpha("black", .32)
        Behavior on opacity { NumberAnimation { duration: Theme.effects } }
    }
    enter: Transition {
        ParallelAnimation {
            NumberAnimation { property: "scale"; from: .92; to: 1; duration: Theme.spatial; easing.type: Easing.OutBack; easing.overshoot: Theme.overshoot }
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Theme.effects }
        }
    }
    exit: Transition {
        ParallelAnimation {
            NumberAnimation { property: "scale"; to: .96; duration: Theme.fastEffects }
            NumberAnimation { property: "opacity"; to: 0; duration: Theme.fastEffects }
        }
    }
    background: Rectangle { radius: Theme.xl; color: d.cs.surfaceContainerHigh }
    implicitHeight: col.implicitHeight + topPadding + bottomPadding
    contentItem: Column {
        id: col
        spacing: 16
        Icon { visible: d.icon !== ""; icon: d.icon; size: 24; color: d.cs.secondary; anchors.horizontalCenter: parent.horizontalCenter }
        Text {
            width: parent.width
            text: d.headline
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: d.cs.fgSurface
            font.pixelSize: Theme.headlineSmall
            font.weight: Font.Bold
        }
        Column { id: content; width: parent.width; spacing: 12 }
        Row {
            anchors.right: parent.right
            spacing: 8
            topPadding: 8
            PillButton { cs: d.cs; kind: "text"; text: "Cancel"; onClicked: d.reject() }
            PillButton { id: ok; cs: d.cs; kind: "filled"; text: d.okText; icon: d.okIcon; onClicked: d.accept() }
        }
    }
    onOpened: ok.forceActiveFocus()
}
