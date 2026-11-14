import QtQuick
import QtQuick.Shapes
import M3E

// An Expressive shape with an icon on it: a circle, a "cookie" with soft scallops, a sunny burst, a clover… Each is
// a polar outline r(θ) = 1 − a + a·cos(nθ), as in LoadingShape. Changing [shape] morphs the outline with a spring and
// turns it a little; changing [icon] pops the new icon in.
Item {
    id: b
    property Scheme cs: Theme.scheme
    property string shape: "cookie8"
    property string icon: ""
    property color color: cs.primary
    property color iconColor: cs.fgPrimary
    property real size: 120
    property real iconSize: size * .4
    implicitWidth: size
    implicitHeight: size

    readonly property var shapes: ({
        circle: [0, 0], cookie8: [8, .075], sunny: [12, .05], clover: [4, .13], flower: [6, .09],
        penta: [5, .11], cookie7: [7, .09], cookie9: [9, .07]
    })
    property var fromShape: shapes[shape] || [0, 0]
    property var toShape: fromShape
    property real k: 1
    property real turn: 0
    function radius(s, th) { return s[0] === 0 ? 1 : 1 - s[1] + s[1] * Math.cos(s[0] * th) }
    onShapeChanged: {
        const target = shapes[shape] || [0, 0]
        fromShape = toShape  // a morph cut short starts again from the shape it was heading for
        toShape = target
        morph.restart()
    }
    ParallelAnimation {
        id: morph
        NumberAnimation { target: b; property: "k"; from: 0; to: 1; duration: Theme.slowSpatial; easing.type: Easing.OutBack; easing.overshoot: 1.2 }
        NumberAnimation { target: b; property: "turn"; to: b.turn + 22.5; duration: Theme.slowSpatial; easing.type: Easing.OutBack; easing.overshoot: 1.2 }
    }

    Shape {
        anchors.fill: parent
        rotation: b.turn
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: b.color
            strokeColor: "transparent"
            PathPolyline {
                path: {
                    const R = b.size / 2 * .98, c = b.size / 2, pts = []
                    for (let i = 0; i <= 96; i++) {
                        const th = i / 96 * 2 * Math.PI
                        const r0 = b.radius(b.fromShape, th), r1 = b.radius(b.toShape, th)
                        const rr = R * (r0 + (r1 - r0) * b.k)
                        pts.push(Qt.point(c + rr * Math.cos(th), c + rr * Math.sin(th)))
                    }
                    return pts
                }
            }
        }
    }
    Icon {
        id: glyph
        anchors.centerIn: parent
        icon: b.icon
        size: b.iconSize
        color: b.iconColor
        onIconChanged: pop.restart()
        SequentialAnimation {
            id: pop
            NumberAnimation { target: glyph; property: "scale"; from: .6; to: 1; duration: Theme.fastSpatial; easing.type: Easing.OutBack; easing.overshoot: Theme.fastOvershoot }
        }
    }
}
