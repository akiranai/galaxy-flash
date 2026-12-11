pragma ComponentBehavior: Bound
import QtQuick
import ".."
import "../sky.js" as Model

// The window's background: the moonlit sky the house apps share, in layers so as little as
// possible changes.
//   still      deep sky, the lavender glow, the moon's halo, the horizon haze and the far
//              stars. Painted on resize and when the clock's tint has moved.
//   moon       the shaded crescent, rendered once, then only scaled and placed.
//   aurora     three soft ribbons on a tiny picture stretched over the top of the window;
//              repainted four times a second while the sky is live.
//   stars      the middle and near stars, each a small picture. About 25 twinkle: eight
//              times a second their brightness is set. The pointer shifts the two layers.
//   shoot      the odd shooting star.
// The sky is live only while `moving` is allowed (the window says when: never while a phone
// is being downloaded for, checked or written), the window is focused and showing, and
// Reduce motion is off. Otherwise it is one still frame and nothing runs.
Item {
    id: root

    property bool moving: false       // the window allows motion on this screen
    property real pointerX: 0         // -1..1 across the window, for the parallax
    property real pointerY: 0

    readonly property bool shown: visible && Window.window !== null && Window.window.visible
    readonly property bool live: moving && shown && Window.window.active && !Theme.reduceMotion
    readonly property var moon: Model.moonPlace(Math.max(1, width), Math.max(1, height))
    property var tint: Model.tintNow()
    readonly property var colours: Model.skyPalette(tint)
    readonly property var twinklers: Model.pickTwinklers(Math.max(1, width), Math.max(1, height), moon, 25)
    property real startedAt: Date.now()
    property real auroraAt: Theme.reduceMotion ? Model.STILL_T : 0   // seconds; the frame the aurora shows

    Accessible.ignored: true
    clip: true
    onColoursChanged: { still.requestPaint(); aurora.requestPaint() }
    onLiveChanged: if (!live) shoot.stop()

    Timer {   // the clock's tint: looked at every ten minutes, only while the window shows
        interval: 600000
        repeat: true
        running: root.shown
        onTriggered: {
            const next = Model.tintNow()
            if (!Model.sameTint(next, root.tint))
                root.tint = next
        }
    }

    Timer {   // the slow loop: the twinkle every tick, the aurora every second tick
        property int ticks: 0

        interval: 125
        repeat: true
        running: root.live
        onTriggered: {
            const t = (Date.now() - root.startedAt) / 1000
            if (ticks++ % 2 === 0) {
                root.auroraAt = t
                aurora.requestPaint()
            }
            for (const i of root.twinklers) {
                const s = Model.STARS[i]
                const item = (s.layer === 1 ? middle : near).itemAt(s.index - (s.layer === 1 ? 132 : 194))
                if (item)
                    item.level = Model.starAlpha(s, t)
            }
        }
    }

    Timer {   // a shooting star every 40 to 90 seconds
        interval: Model.nextShootIn()
        repeat: true
        running: root.live
        onTriggered: {
            interval = Model.nextShootIn()
            const plan = Model.planShoot(root.width, root.height, root.moon)
            if (plan)
                shoot.fire(plan)
        }
    }

    // the still layer
    Canvas {
        id: still

        anchors.fill: parent
        renderStrategy: Canvas.Immediate
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()

        onPaint: {
            const ctx = getContext("2d")
            const w = width, h = height, pal = root.colours, moon = root.moon
            if (w <= 0 || h <= 0)
                return
            ctx.reset()
            ctx.fillStyle = Model.rgba(pal.bg, 1)
            ctx.fillRect(0, 0, w, h)
            const big = Math.max(w, h)
            // the lavender glow the moon throws over the upper sky
            let g = ctx.createRadialGradient(moon.x, moon.y - moon.r * 0.4, 0, moon.x, moon.y - moon.r * 0.4, big * 0.78)
            g.addColorStop(0, Model.rgba(pal.glow, 0.2))
            g.addColorStop(0.3, Model.rgba(pal.glow, 0.085))
            g.addColorStop(0.65, Model.rgba(pal.glow, 0.025))
            g.addColorStop(1, Model.rgba(pal.glow, 0))
            ctx.fillStyle = g
            ctx.fillRect(0, 0, w, h)
            // a faint warmth low on the left
            g = ctx.createRadialGradient(w * 0.08, h * 1.08, 0, w * 0.08, h * 1.08, big * 0.5)
            g.addColorStop(0, Model.rgba(Model.COL.glow2, 0.07))
            g.addColorStop(1, Model.rgba(Model.COL.glow2, 0))
            ctx.fillStyle = g
            ctx.fillRect(0, 0, w, h)
            // the horizon haze (stronger at dawn and dusk)
            const hg = pal.hazeGain, ht = pal.hazeTop
            g = ctx.createLinearGradient(0, h * ht, 0, h)
            g.addColorStop(0, Model.rgba(pal.haze, 0))
            g.addColorStop(0.55, Model.rgba(pal.haze, 0.035 * hg))
            g.addColorStop(0.85, Model.rgba(pal.haze, 0.08 * hg))
            g.addColorStop(1, Model.rgba(pal.haze, Math.min(1, 0.12 * hg)))
            ctx.fillStyle = g
            ctx.fillRect(0, h * ht, w, h * (1 - ht))
            // the far stars: small and dim, part of the still sky
            for (const s of Model.STARS) {
                if (s.layer !== 0)
                    continue
                const a = Model.staticAlpha(s) * Model.starVis(s, w, h, moon)
                if (a < 0.02)
                    continue
                const x = s.x * w, y = s.y * h, half = s.size * 1.7, c = Model.STAR_TINTS[s.tint]
                g = ctx.createRadialGradient(x, y, 0, x, y, half)
                g.addColorStop(0, Model.rgba(c, a))
                g.addColorStop(0.16, Model.rgba(c, 0.92 * a))
                g.addColorStop(0.32, Model.rgba(c, 0.28 * a))
                g.addColorStop(0.6, Model.rgba(c, 0.06 * a))
                g.addColorStop(1, Model.rgba(c, 0))
                ctx.fillStyle = g
                ctx.fillRect(x - half, y - half, half * 2, half * 2)
            }
            // the halo: glare around the lit part
            const L = Model.moonLight(Model.CRESCENT_AGE), hb = 0.35 + 0.65 * Math.sqrt(L.lit)
            const hx = moon.x + L.lx * Math.cos(Model.MOON_TILT) * moon.r * 0.55
            const hy = moon.y + L.lx * Math.sin(Model.MOON_TILT) * moon.r * 0.55
            g = ctx.createRadialGradient(hx, hy, 0, hx, hy, moon.r * 3.4)
            g.addColorStop(0, Model.rgba(pal.halo, 0.17 * hb))
            g.addColorStop(0.3, Model.rgba(pal.halo, 0.075 * hb))
            g.addColorStop(0.6, Model.rgba(pal.halo, 0.022 * hb))
            g.addColorStop(1, Model.rgba(pal.halo, 0))
            ctx.fillStyle = g
            ctx.fillRect(hx - moon.r * 3.4, hy - moon.r * 3.4, moon.r * 6.8, moon.r * 6.8)
            // the moon's body hides the glow behind it, so its dark part reads as a sphere
            g = ctx.createRadialGradient(moon.x, moon.y, 0, moon.x, moon.y, moon.r)
            g.addColorStop(0, Model.rgba(pal.bg, 0.55))
            g.addColorStop(0.9, Model.rgba(pal.bg, 0.5))
            g.addColorStop(1, Model.rgba(pal.bg, 0))
            ctx.fillStyle = g
            ctx.fillRect(moon.x - moon.r, moon.y - moon.r, moon.r * 2, moon.r * 2)
        }
    }

    // the crescent
    Canvas {
        readonly property int size: Model.MOON_R0 * 2 + 4

        x: root.moon.x - size / 2
        y: root.moon.y - size / 2
        width: size
        height: size
        scale: root.moon.r / Model.MOON_R0
        smooth: true
        opacity: Model.MOON_ALPHA * (1 - 0.42 * Model.moonLight(Model.CRESCENT_AGE).lit)
        renderStrategy: Canvas.Immediate

        onPaint: {
            const ctx = getContext("2d")
            const img = ctx.createImageData(size, size)
            Model.paintMoon(img.data, size)
            ctx.drawImage(img, 0, 0)   // putImageData alone leaves the canvas unmarked, and nothing shows
        }
    }

    // the aurora
    Canvas {
        id: aurora

        width: Model.AW
        height: Model.AH
        smooth: true
        renderStrategy: Canvas.Immediate
        transform: Scale {
            xScale: root.width / Model.AW
            yScale: root.height * 0.52 / Model.AH
        }

        // the three ribbons' colour strips, as plain strings: read once, not a list looked up per column
        readonly property var profiles: [0, 1, 2].map(i => String(Qt.resolvedUrl("../../assets/ribbon-%1.png".arg(i))))

        Component.onCompleted: profiles.forEach(url => loadImage(url))
        onImageLoaded: requestPaint()
        onPaint: {
            const strips = profiles
            if (strips.every(url => isImageLoaded(url)))
                Model.drawAurora(getContext("2d"), strips, root.colours.auroraGain, root.auroraAt)
        }
    }

    // the middle and near stars; the pointer shifts the two layers by a few pixels
    component StarLayer: Item {
        id: layer

        required property int depth       // 1 middle, 2 near
        required property real reach      // how far (px) the layer follows the pointer

        function itemAt(i: int): Item {
            return repeater.itemAt(i)
        }

        width: root.width
        height: root.height
        x: root.live ? root.pointerX * reach : 0
        y: root.live ? root.pointerY * reach * 0.7 : 0

        Behavior on x { enabled: !Theme.reduceMotion; SmoothedAnimation { duration: 600; velocity: -1 } }
        Behavior on y { enabled: !Theme.reduceMotion; SmoothedAnimation { duration: 600; velocity: -1 } }

        Repeater {
            id: repeater

            model: Model.starsOf(layer.depth)

            Image {
                id: star

                required property var modelData
                property real level: Model.staticAlpha(modelData)   // set by the twinkle
                readonly property real seen: Model.starVis(modelData, root.width, root.height, root.moon)

                x: modelData.x * root.width - width / 2
                y: modelData.y * root.height - height / 2
                width: modelData.size * 3.4
                height: width
                source: "../../assets/star-%1.png".arg(modelData.tint)
                opacity: level * seen
                visible: opacity >= 0.02

                Repeater {   // a four-point glint: two thin rays fading out
                    model: star.modelData.glint ? [[44, 1], [1, 36]] : []

                    Rectangle {
                        id: ray

                        required property var modelData

                        anchors.centerIn: parent
                        width: modelData[0]
                        height: modelData[1]
                        opacity: 0.42
                        gradient: Gradient {
                            orientation: ray.width > ray.height ? Gradient.Horizontal : Gradient.Vertical
                            GradientStop { position: 0; color: Model.rgba(Model.STAR_TINTS[star.modelData.tint], 0) }
                            GradientStop { position: 0.5; color: Model.rgba(Model.STAR_TINTS[star.modelData.tint], 0.9) }
                            GradientStop { position: 1; color: Model.rgba(Model.STAR_TINTS[star.modelData.tint], 0) }
                        }
                    }
                }
            }
        }
    }

    StarLayer { id: middle; depth: 1; reach: 9 }
    StarLayer { id: near; depth: 2; reach: 16 }

    // the shooting star: a head with a thin tail, moved along its path once
    Item {
        id: shoot

        property var plan: null
        property real along: 0   // 0..1 of the path

        function fire(next) {
            plan = next
            flight.duration = next.dur
            flight.restart()
        }
        function stop() {
            flight.stop()
            along = 0
            plan = null
        }

        visible: plan !== null && flight.running
        x: plan ? plan.x0 + (plan.x1 - plan.x0) * along : 0
        y: plan ? plan.y0 + (plan.y1 - plan.y0) * along : 0
        rotation: plan ? plan.angle : 0
        opacity: Model.smooth(0, 0.12, along) * (1 - Model.smooth(0.55, 1, along))

        NumberAnimation {
            id: flight

            target: shoot
            property: "along"
            from: 0
            to: 1
        }

        Rectangle {   // the tail, behind the head
            x: -width
            y: -1
            width: shoot.plan ? shoot.plan.len * 0.38 * Math.min(1, 0.15 + shoot.along / 0.35) : 0
            height: 2
            opacity: 0.85
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Model.rgba(Model.COL.text, 0) }
                GradientStop { position: 0.7; color: Model.rgba(Model.mix(Model.COL.text, Model.COL.lavender, 0.4), 0.35) }
                GradientStop { position: 1; color: Model.rgba(Model.COL.text, 0.95) }
            }
        }

        Image {
            x: -3
            y: -3
            width: 6
            height: 6
            source: "../../assets/star-0.png"
        }
    }
}
