import QtQuick
import QtQuick.Controls.Basic
import M3E

// Material's outlined text field: the label sits on the outline, the outline thickens in the primary color while
// focused and turns the error color when [error]. [trailing] is an icon button inside the field (a folder picker).
Item {
    id: f
    property Scheme cs: Theme.scheme
    property string label: ""
    property alias text: input.text
    property alias cursorPosition: input.cursorPosition
    property string placeholder: ""
    property bool error: false
    property string trailing: ""
    property string trailingTip: ""
    property color fieldBackground: cs.surface   // what's behind the field, to cut the outline under the label
    signal edited()
    signal trailingClicked()
    implicitHeight: 56
    implicitWidth: 320
    readonly property color accent: error ? cs.error : input.activeFocus ? cs.primary : cs.outline

    Rectangle {
        anchors.fill: parent
        radius: Theme.xs + 4
        color: "transparent"
        border.width: input.activeFocus || f.error ? 2 : 1
        border.color: f.accent
    }
    Rectangle { // a gap in the outline under the label
        x: 12; y: -1
        width: lab.implicitWidth + 8; height: 3
        color: f.fieldBackground
    }
    Text {
        id: lab
        x: 16; y: -implicitHeight / 2
        text: f.label
        color: f.error ? f.cs.error : input.activeFocus ? f.cs.primary : f.cs.fgSurfaceVariant
        font.pixelSize: 12
        font.weight: Font.DemiBold
    }
    TextField {
        id: input
        anchors.left: parent.left; anchors.right: trail.visible ? trail.left : parent.right
        anchors.verticalCenter: parent.verticalCenter
        leftPadding: 16; rightPadding: 8
        color: f.cs.fgSurface
        placeholderText: f.placeholder
        placeholderTextColor: f.cs.fgSurfaceVariant
        selectionColor: f.cs.primary
        selectedTextColor: f.cs.fgPrimary
        font.pixelSize: 15
        background: null
        selectByMouse: true
        Accessible.name: f.label
        onTextEdited: f.edited()
    }
    IconButton {
        id: trail
        visible: f.trailing !== ""
        anchors.right: parent.right; anchors.rightMargin: 6
        anchors.verticalCenter: parent.verticalCenter
        cs: f.cs
        icon: f.trailing
        tip: f.trailingTip
        onClicked: f.trailingClicked()
    }
}
