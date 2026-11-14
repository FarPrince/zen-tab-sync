import QtQuick
import QtQuick.Controls.Basic
import M3E

// A scrolling page: content in a centred column at most 780 dp wide, with the guideline's wheel smoothing.
Flickable {
    id: f
    property var app
    default property alias content: col.data
    readonly property real side: app && app.narrow ? 16 : 32
    contentWidth: width
    contentHeight: col.implicitHeight + (app && app.narrow ? 24 : 28) + 96
    boundsBehavior: Flickable.StopAtBounds
    clip: true
    Column {
        id: col
        x: Math.max(f.side, (f.width - width) / 2)
        y: f.app && f.app.narrow ? 24 : 28
        width: Math.min(780, f.width - 2 * f.side)
        spacing: 0
    }
    ScrollBar.vertical: ScrollBar {
        policy: ScrollBar.AsNeeded
        contentItem: Rectangle { implicitWidth: 6; radius: 3; color: Theme.scheme.outlineVariant }
    }
    WheelScroll { view: f }
}
