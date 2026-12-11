.pragma library

// The sums behind the moonlit sky the house apps share: a seeded star field, the fixed
// crescent and its place, the aurora ribbons' slow paths, the tint that follows the clock,
// and the odd shooting star. Nothing here touches the window.

var TAU = Math.PI * 2
var SEED = 20261209
var STILL_T = 42            // the moment the still frame shows
var AW = 320, AH = 144      // the aurora picture: tiny, stretched soft over the top of the window
var EDGE = 0.84             // where in a ribbon's profile the bright lower edge sits
var AURORA_GAIN = 0.72
var MOON_R0 = 120           // the moon is rendered once at this radius, then scaled
var MOON_ALPHA = 0.5
var MOON_TILT = 0.28        // the lit side turned a little downward, as an evening crescent leans
var CRESCENT_AGE = 0.14     // always the same clear waxing crescent

// the house colours the sky is built from
var COL = {
    text: [241, 234, 219], bg: [11, 14, 32], glow: [132, 118, 230], glow2: [229, 154, 174],
    lavender: [169, 166, 255], teal: [106, 191, 191], mint: [111, 214, 176], blue: [143, 208, 255],
    gold: [227, 184, 102], rose: [229, 154, 174]
}

function seeded(seed) {   // mulberry32: the same seed gives the same sky every launch
    var a = seed >>> 0
    return function () {
        a = (a + 0x6d2b79f5) >>> 0
        var t = a
        t = Math.imul(t ^ (t >>> 15), t | 1)
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296
    }
}

function clamp01(x) { return Math.min(1, Math.max(0, x)) }
function smooth(a, b, x) { var t = clamp01((x - a) / (b - a)); return t * t * (3 - 2 * t) }
function mix(a, b, f) { return [0, 1, 2].map(function (i) { return Math.round(a[i] + (b[i] - a[i]) * f) }) }
function rgba(c, a) { return Qt.rgba(c[0] / 255, c[1] / 255, c[2] / 255, a) }

// ---- the stars ----

// `n` stars at 0..1 of the window, so a resize stretches the sky and never reshuffles it. Three
// depths (0 far: many, small, dim; 2 near: few, larger, brighter); about a third lie along a
// faint diagonal band. tint: 0 ivory, 1 lavender, 2 blue-white, 3 gold. Every third near star
// carries a four-point glint.
function makeStars(n) {
    var r = seeded(SEED)
    var out = []
    var far = Math.round(n * 0.6), mid = Math.round(n * 0.28)
    var nearIndex = 0
    for (var i = 0; i < n; i++) {
        var layer = i < far ? 0 : i < far + mid ? 1 : 2
        var x = r(), y = r()
        if (r() < 0.34) {
            var along = r()
            var off = Math.sqrt(-2 * Math.log(1 - r() * 0.999)) * Math.cos(TAU * r()) * 0.07
            x = along + off * 0.45
            y = 0.92 - along * 0.85 + off
            x = ((x % 1) + 1) % 1
            y = Math.min(0.999, Math.max(0, y))
        }
        var k = r()
        var size = [0.8 + k * 0.5, 1.15 + k * 0.5, 1.75 + k * 0.9][layer]
        var alpha = [0.36 + r() * 0.3, 0.45 + r() * 0.3, 0.64 + r() * 0.32][layer]
        var pick = r()
        var sp = 0.35 + r() * 1.3
        var glint = layer === 2 && nearIndex++ % 3 === 0
        var tw = glint ? 0.22 : 0.25 + r() * 0.3
        out.push({ index: i, x: x, y: y, layer: layer, size: size, alpha: alpha,
                   tint: pick < 0.78 ? 0 : pick < 0.88 ? 1 : pick < 0.96 ? 2 : 3,
                   tw: tw, sp: sp, sp2: sp * (0.31 + r() * 0.22), ph: r() * TAU, ph2: r() * TAU, glint: glint })
    }
    return out
}

// How bright a star is at time `t` (seconds): two slow waves of its own, so the dips come irregularly.
function starAlpha(s, t) {
    var f = (0.5 + 0.5 * Math.sin(t * s.sp + s.ph)) * (0.5 + 0.5 * Math.sin(t * s.sp2 + s.ph2))
    return s.alpha * (1 - s.tw * f)
}

// The brightness a still star is drawn at: its average over the two waves.
function staticAlpha(s) { return s.alpha * (1 - s.tw * 0.25) }

// How much of a star shows: none behind the moon's disc, fewer in its glow and in the haze.
function starVis(s, w, h, moon) {
    var dx = s.x * w - moon.x, dy = s.y * h - moon.y, dist = Math.sqrt(dx * dx + dy * dy)
    var near = dist < moon.r * 1.12 ? 0 : 0.2 + 0.8 * smooth(moon.r * 1.12, moon.r * 2.9, dist)
    return near * (1 - 0.65 * smooth(0.78, 1, s.y))
}

// Which stars twinkle (their indices): about `n` of the middle and near ones that show, glints first.
function pickTwinklers(w, h, moon, n) {
    var vis = STARS.map(function (s) { return starVis(s, w, h, moon) })
    var ok = STARS.filter(function (s) { return s.layer > 0 && vis[s.index] > 0.02 })
    var glints = ok.filter(function (s) { return s.glint })
    var rest = ok.filter(function (s) { return !s.glint }).sort(function (a, b) {
        return b.tw * b.alpha * vis[b.index] - a.tw * a.alpha * vis[a.index] || a.index - b.index
    })
    return glints.concat(rest).slice(0, n).map(function (s) { return s.index })
}

var STARS = makeStars(220)
function starsOf(layer) { return STARS.filter(function (s) { return s.layer === layer }) }
var STAR_TINTS = [COL.text, mix(COL.text, COL.lavender, 0.6), mix(COL.text, COL.blue, 0.55), mix(COL.text, COL.gold, 0.6)]

// ---- the moon ----

function moonLight(age) {
    return {
        lx: Math.sin(TAU * age), lz: -Math.cos(TAU * age),
        lit: (1 - Math.cos(TAU * age)) / 2,
        earthshine: Math.pow((1 + Math.cos(TAU * age)) / 2, 1.5)
    }
}

// near the top right of the window
function moonPlace(w, h) {
    var r = Math.min(180, Math.max(52, 0.075 * Math.min(w, 1.5 * h)))
    return { x: Math.min(w - r * 1.1, w - r - Math.max(0.035 * w, r * 0.35)), y: r * 0.85 + 0.025 * h, r: r }
}

function valueNoise(seed) {
    var r = seeded(seed)
    var N = 64, g = []
    for (var i = 0; i < N * N; i++) g.push(r())
    function at(x, y) { return g[((y % N + N) % N) * N + ((x % N + N) % N)] }
    return function (x, y) {
        var xi = Math.floor(x), yi = Math.floor(y), fx = x - xi, fy = y - yi
        var sx = fx * fx * (3 - 2 * fx), sy = fy * fy * (3 - 2 * fy)
        var a = at(xi, yi) + (at(xi + 1, yi) - at(xi, yi)) * sx
        var b = at(xi, yi + 1) + (at(xi + 1, yi + 1) - at(xi, yi + 1)) * sx
        return a + (b - a) * sy
    }
}

// The crescent, pixel by pixel into `data` (size × size, RGBA): lit like a sphere so the rim
// is as bright as the middle, faint darker seas, a little earthshine on the dark part.
function paintMoon(data, size) {
    var L = moonLight(CRESCENT_AGE)
    var R = MOON_R0, c = size / 2
    var n = valueNoise(SEED + 7)
    var lx = L.lx * Math.cos(MOON_TILT), ly = L.lx * Math.sin(MOON_TILT), lz = L.lz
    var lit = COL.text, earth = mix(COL.blue, COL.lavender, 0.4)
    var es = 0.06 * L.earthshine + 0.015
    for (var py = 0; py < size; py++) {
        for (var px = 0; px < size; px++) {
            var nx = (px + 0.5 - c) / R, ny = (py + 0.5 - c) / R
            var d2 = nx * nx + ny * ny
            var cov = Math.min(1, Math.max(0, (1 - Math.sqrt(d2)) * R + 0.5))
            if (cov <= 0)
                continue
            var nz = Math.sqrt(Math.max(0, 1 - d2))
            var mu0 = nx * lx + ny * ly + nz * lz
            var ls = mu0 > 0 ? Math.min(1.15, (2 * mu0) / (mu0 + nz + 0.02)) : 0
            var u = px / size, v = py / size
            var low = 0.6 * n(u * 3.1 + 11, v * 3.1 + 5) + 0.4 * n(u * 6.3 + 3, v * 6.3 + 17)
            var a = 0.95 - 0.24 * smooth(0.5, 0.72, low) + 0.07 * (n(u * 19 + 31, v * 19 + 7) - 0.5)
            var sun = ls * smooth(-0.015, 0.12, mu0) * a
            var shine = es * (0.55 + 0.45 * nz) * a * (1 - smooth(0, 0.2, mu0))
            var lum = sun + shine
            if (lum <= 0)
                continue
            var f = sun / lum, o = (py * size + px) * 4
            data[o] = earth[0] + (lit[0] - earth[0]) * f
            data[o + 1] = earth[1] + (lit[1] - earth[1]) * f
            data[o + 2] = earth[2] + (lit[2] - earth[2]) * f
            data[o + 3] = Math.min(255, lum * 255) * cov
        }
    }
}

// ---- the aurora ----

var RIBBONS = [
    { y: 0.46, tilt: -0.1, bow: 0.1, amp: [0.07, 0.03, 0.01], fq: [0.8, 2.1, 5.3], w: [1 / 97, -1 / 61, 1 / 43], ph: [0.3, 1.9, 4.2], h: 0.42, alpha: 0.95, env: [0.62, 1 / 131, 0.7] },
    { y: 0.3, tilt: 0.07, bow: 0.06, amp: [0.05, 0.025, 0.009], fq: [1.1, 2.7, 6.1], w: [-1 / 113, 1 / 71, -1 / 53], ph: [2.2, 0.4, 3.3], h: 0.3, alpha: 0.85, env: [0.9, -1 / 157, 2.4] },
    { y: 0.58, tilt: 0.05, bow: 0.05, amp: [0.04, 0.02, 0.008], fq: [0.6, 1.9, 4.7], w: [1 / 89, 1 / 67, -1 / 47], ph: [4.1, 2.8, 0.9], h: 0.34, alpha: 0.5, env: [0.45, 1 / 173, 4.4] }
]

function auroraRibbon(i, u, t) {
    var R = RIBBONS[i]
    var c = u - 0.5
    var y = R.y + R.tilt * c + R.bow * 4 * c * c
    for (var k = 0; k < 3; k++)
        y += R.amp[k] * Math.sin(TAU * (R.fq[k] * u + R.w[k] * t) + R.ph[k])
    var e = Math.pow(0.5 + 0.5 * Math.sin(TAU * (R.env[0] * u + R.env[1] * t) + R.env[2]), 2.2)
    var rays = 0.84 + 0.16 * (0.55 * Math.sin(TAU * 11 * u + t * 0.13 + i)
        + 0.3 * Math.sin(TAU * 23 * u - t * 0.09 + 1 + i)
        + 0.15 * Math.sin(TAU * 37 * u + t * 0.05 + 2 * i))
    // one shared answer, written over on every call: this runs a thousand times a frame, and
    // a fresh object each time made the engine stop to tidy memory on every call
    RIBBON_AT.y = y
    RIBBON_AT.a = clamp01(R.alpha * (0.04 + 0.96 * e) * rays)
    RIBBON_AT.h = R.h * (0.8 + 0.35 * e)
    return RIBBON_AT
}
var RIBBON_AT = { y: 0, a: 0, h: 0 }

var SH = 96   // height of a ribbon's colour profile picture

// The three ribbons at time `t`, added together on the small aurora canvas: each column is
// its ribbon's profile (a bright soft lower edge, a long fade upwards; assets/ribbon-N.png,
// one pixel wide) stretched to the ribbon's height there. `profiles` are their addresses.
function drawAurora(ctx, profiles, gain, t) {
    ctx.globalCompositeOperation = "source-over"
    ctx.globalAlpha = 1
    ctx.clearRect(0, 0, AW, AH)
    ctx.globalCompositeOperation = "lighter"
    for (var i = 0; i < RIBBONS.length; i++) {
        for (var x = 0; x < AW; x++) {
            var r = auroraRibbon(i, (x + 0.5) / AW, t)
            if (r.a < 0.01)
                continue
            var hh = r.h * AH
            ctx.globalAlpha = r.a * AURORA_GAIN * gain
            ctx.drawImage(profiles[i], 0, 0, 1, SH, x, r.y * AH - hh, 1, hh / EDGE)
        }
    }
    ctx.globalCompositeOperation = "source-over"
    ctx.globalAlpha = 1
}

// ---- shooting stars ----

// Milliseconds until the next one: 40 to 90 seconds.
function nextShootIn() { return 40000 + Math.random() * 50000 }

function segmentHitsRect(x0, y0, x1, y1, r) {   // Liang–Barsky
    var dx = x1 - x0, dy = y1 - y0, lo = 0, hi = 1
    var pq = [[-dx, x0 - r.left], [dx, r.right - x0], [-dy, y0 - r.top], [dy, r.bottom - y0]]
    for (var i = 0; i < 4; i++) {
        var p = pq[i][0], q = pq[i][1]
        if (p === 0) { if (q < 0) return false; continue }
        var t = q / p
        if (p < 0) { if (t > hi) return false; if (t > lo) lo = t } else { if (t < lo) return false; if (t < hi) hi = t }
    }
    return lo <= hi
}

function segDist(px, py, x0, y0, x1, y1) {
    var dx = x1 - x0, dy = y1 - y0
    var q = clamp01(((px - x0) * dx + (py - y0) * dy) / Math.max(1e-9, dx * dx + dy * dy))
    return Math.sqrt(Math.pow(px - (x0 + dx * q), 2) + Math.pow(py - (y0 + dy * q), 2))
}

// A path for one shooting star: starts high, falls shallow, never crosses the middle of the
// window or the moon. null when no such path was found this time.
function planShoot(w, h, moon) {
    var avoid = { left: 0.2 * w, top: 0.2 * h, right: 0.8 * w, bottom: h }
    for (var i = 0; i < 12; i++) {
        var x0 = w * (0.04 + 0.92 * Math.random())
        var y0 = h * (0.02 + 0.14 * Math.random())
        var dir = Math.random() < 0.5 ? -1 : 1
        var ang = (14 + 18 * Math.random()) * Math.PI / 180
        var len = Math.min(440, w * (0.09 + 0.08 * Math.random()))
        var x1 = x0 + dir * Math.cos(ang) * len, y1 = y0 + Math.sin(ang) * len
        if (x1 < -40 || x1 > w + 40)
            continue
        if (segmentHitsRect(x0, y0, x1, y1, avoid))
            continue
        if (segDist(moon.x, moon.y, x0, y0, x1, y1) < moon.r * 1.4)
            continue
        return { x0: x0, y0: y0, x1: x1, y1: y1, len: len, dur: 700 + 600 * Math.random(),
                 angle: Math.atan2(y1 - y0, x1 - x0) * 180 / Math.PI }
    }
    return null
}

// ---- the colours, and the time of day ----

function saturate(c, k) {
    var g = (c[0] + c[1] + c[2]) / 3
    return c.map(function (v) { return Math.round(Math.min(255, Math.max(0, g + (v - g) * k))) })
}

// Four tints blended by the local clock (fixed times, no location): dawn 05:30 to 08:00, day
// to 17:00, dusk to 20:00, deep night after. Each change takes an hour.
function dayTint(minutes) {
    var m = ((minutes % 1440) + 1440) % 1440
    function up(at) { return smooth(at - 30, at + 30, m) }
    var dawn = up(330) * (1 - up(480))
    var day = up(480) * (1 - up(1020))
    var dusk = up(1020) * (1 - up(1200))
    return { dawn: dawn, day: day, dusk: dusk, night: Math.max(0, 1 - dawn - day - dusk) }
}

function tintNow() {
    var d = new Date()
    return dayTint(d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60)
}

function sameTint(a, b) {
    return ["dawn", "day", "dusk", "night"].every(function (k) { return Math.abs(a[k] - b[k]) < 0.01 })
}

// The sky's colours moved by the tint. The window stays dark at every hour.
function skyPalette(tint) {
    var col = COL
    var teal = mix(col.teal, col.mint, 0.15)
    var top = mix(col.lavender, col.blue, 0.15)
    var haze = mix(col.glow2, col.glow, 0.45)
    var t = {
        night: { bg: col.bg, glow: col.glow, haze: haze, hazeGain: 1, hazeTop: 0.62, auroraGain: 1 },
        dawn: { bg: mix(col.bg, col.rose, 0.035), glow: mix(col.glow, col.rose, 0.2), haze: saturate(mix(col.rose, col.lavender, 0.2), 1.15), hazeGain: 1.35, hazeTop: 0.46, auroraGain: 0.8 },
        day: { bg: mix(col.bg, col.blue, 0.05), glow: mix(col.glow, col.blue, 0.25), haze: mix(haze, col.blue, 0.45), hazeGain: 1.2, hazeTop: 0.56, auroraGain: 0.7 },
        dusk: { bg: mix(col.bg, col.rose, 0.025), glow: mix(col.glow, col.rose, 0.18), haze: saturate(mix(col.gold, col.rose, 0.3), 1.35), hazeGain: 1.4, hazeTop: 0.44, auroraGain: 0.9 }
    }
    var names = ["dawn", "day", "dusk", "night"]
    function colour(key) {
        return [0, 1, 2].map(function (i) {
            return Math.round(Math.min(255, Math.max(0, names.reduce(function (s, n) { return s + tint[n] * t[n][key][i] }, 0))))
        })
    }
    function number(key) { return names.reduce(function (s, n) { return s + tint[n] * t[n][key] }, 0) }
    return {
        ribbons: [[teal, col.lavender], [col.lavender, top], [mix(teal, col.lavender, 0.25), col.lavender]],
        halo: mix(col.text, col.lavender, 0.55),
        bg: colour("bg"), glow: colour("glow"), haze: colour("haze"),
        hazeGain: number("hazeGain"), hazeTop: number("hazeTop"), auroraGain: number("auroraGain")
    }
}
