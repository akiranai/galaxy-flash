.pragma library

function gb(bytes) {
    return bytes > 0 ? (bytes / 1073741824).toFixed(1) : "0.0"
}

function speed(bytesPerSecond) {
    if (!(bytesPerSecond > 0))
        return "—"
    const mb = bytesPerSecond / 1048576
    return mb >= 1 ? mb.toFixed(1) + " MB/s" : Math.round(bytesPerSecond / 1024) + " kB/s"
}

function eta(seconds) {
    if (!(seconds > 0))
        return "—"
    const s = Math.round(seconds)
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60)
    if (h > 0)
        return h + " h " + String(m).padStart(2, "0") + " min"
    return m > 0 ? m + " min " + String(s % 60).padStart(2, "0") + " s" : s + " s"
}

function fraction(progress) {
    const total = Number(progress?.total ?? 0), done = Number(progress?.done ?? 0)
    return total > 0 ? Math.max(0, Math.min(1, done / total)) : 0
}

function or(value, fallback) {
    return value === undefined || value === null || value === "" ? (fallback ?? "—") : String(value)
}

function duration(seconds) {
    const s = Math.max(0, Math.round(Number(seconds) || 0))
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60)
    if (h > 0)
        return h + " h " + String(m).padStart(2, "0") + " min"
    return m > 0 ? m + " min " + String(s % 60).padStart(2, "0") + " s" : s + " s"
}
