import QtQuick
import M3E

// One side of the comparison: this PC or the shared drive, with its tab count. [dest] marks the side that would
// change. With [empty] set it's an outlined placeholder ("Empty", "Not mounted").
Rectangle {
    id: s
    property Scheme cs: Theme.scheme
    property bool narrow: false
    property string icon: ""
    property string who: ""
    property var data_: null
    property bool dest: false
    property string empty: ""
    property string emptyNote: ""
    implicitHeight: col.implicitHeight + 32
    radius: Theme.lgPlus
    color: empty !== "" ? "transparent" : dest ? cs.surfaceContainerHighest : cs.surfaceContainer
    border.width: empty !== "" ? 2 : 0
    border.color: cs.outlineVariant
    Behavior on color { ColorAnimation { duration: Theme.effects } }
    Column {
        id: col
        x: s.narrow ? 12 : 18; y: 16
        width: s.width - 2 * x
        spacing: 2
        Row {
            width: parent.width
            spacing: 8
            Icon { icon: s.icon; size: 18; color: s.cs.fgSurfaceVariant; anchors.verticalCenter: parent.verticalCenter }
            Text {
                width: parent.width - 26
                text: s.who
                elide: Text.ElideRight
                color: s.cs.fgSurfaceVariant
                font.pixelSize: 13; font.weight: Font.Bold
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Item { width: 1; height: 6 }
        Row {
            visible: s.empty === "" && !!s.data_
            spacing: 6
            Text {
                text: s.data_ ? s.data_.tabs : ""
                color: s.cs.fgSurface
                font.pixelSize: s.narrow ? 30 : 40; font.weight: Font.ExtraBold; font.letterSpacing: -1
                font.features: { "tnum": 1 }
            }
            Text {
                text: s.data_ && s.data_.tabs === 1 ? "tab" : "tabs"
                color: s.cs.fgSurfaceVariant
                font.pixelSize: 15; font.weight: Font.DemiBold
                anchors.baseline: parent.children[0].baseline
            }
        }
        Text {
            visible: s.empty === "" && !!s.data_
            width: parent.width
            wrapMode: Text.Wrap
            text: s.data_ ? s.data_.pinned + " pinned · " + s.data_.workspaces + (s.data_.workspaces === 1 ? " workspace" : " workspaces") : ""
            color: s.cs.fgSurfaceVariant
            font.pixelSize: 13
        }
        Item { width: 1; height: 8; visible: s.empty === "" }
        Row {
            visible: s.empty === "" && !!s.data_ && (s.data_.when || "") !== ""
            width: parent.width
            spacing: 6
            Icon { icon: Icons.schedule; size: 16; color: s.cs.fgSurfaceVariant; anchors.verticalCenter: parent.verticalCenter }
            Text {
                width: parent.width - 22
                wrapMode: Text.Wrap
                text: s.data_ ? s.data_.when || "" : ""
                color: s.cs.fgSurfaceVariant
                font.pixelSize: 13
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Text {
            visible: s.empty !== ""
            text: s.empty
            color: s.cs.fgSurface
            font.pixelSize: 20; font.weight: Font.ExtraBold
            topPadding: 8
        }
        Text {
            visible: s.empty !== "" && s.emptyNote !== ""
            width: parent.width
            wrapMode: Text.WrapAnywhere
            text: s.emptyNote
            color: s.cs.fgSurfaceVariant
            font.pixelSize: 13
        }
    }
}
