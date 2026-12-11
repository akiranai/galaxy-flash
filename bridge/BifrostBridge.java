// GALAXY//FLASH bridge to Bifrost's engine (bifrost-bin 2.1.4), run headless.
//
// Usage: BifrostBridge version-check
//        BifrostBridge latest MODEL REGION
//        BifrostBridge imei MODEL REGION
//        BifrostBridge download MODEL REGION VERSION OUTDIR
//
// stdout carries one JSON object per line ({"event":"progress"|"result"|"error",...}); the
// last line is the result or the error; exit 0/1. Engine chatter goes to stderr.
//
// BifrostBridge itself touches Bifrost only through reflection, so version-check still
// answers when Bifrost's classes changed; every real call lives in BridgeEngine.

import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

public class BifrostBridge {
    static PrintStream json;
    private static final Object EMIT_LOCK = new Object();

    // Every class, method and field the engine uses: {class, member, parameter types...}.
    // A member starting with "#" is a field, "<init>" a constructor, "" only the class.
    static final String[][] USED = {
        {"kotlinx.coroutines.BuildersKt", "runBlocking", "kotlin.coroutines.CoroutineContext", "kotlin.jvm.functions.Function2"},
        {"kotlinx.coroutines.JobKt", "getJob", "kotlin.coroutines.CoroutineContext"},
        {"kotlinx.coroutines.Job", "cancel", "java.util.concurrent.CancellationException"},
        {"kotlinx.coroutines.flow.FlowKt", "first", "kotlinx.coroutines.flow.Flow", "kotlin.coroutines.Continuation"},
        {"kotlin.coroutines.EmptyCoroutineContext", "#INSTANCE"},
        {"tk.zwander.common.util.BugsnagUtils", "getBugsnag"},
        {"com.bugsnag.Bugsnag", "setDelivery", "com.bugsnag.delivery.Delivery"},
        {"com.bugsnag.Bugsnag", "setSessionDelivery", "com.bugsnag.delivery.Delivery"},
        {"com.bugsnag.Bugsnag", "setAutoCaptureSessions", "boolean"},
        {"tk.zwander.common.tools.VersionFetch", "getLatestVersion", "java.lang.String", "java.lang.String", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.data.FetchResult$VersionFetchResult", "getVersionCode"},
        {"tk.zwander.common.data.FetchResult$VersionFetchResult", "getAndroidVersion"},
        {"tk.zwander.common.data.FetchResult$VersionFetchResult", "getError"},
        {"tk.zwander.common.data.imei.IMEIDatabase", "getTacs"},
        {"tk.zwander.common.data.imei.IMEIDatabase", "mapByModel", "java.lang.String"},
        {"tk.zwander.common.data.imei.IMEIGenerator", "makeImeisForTacs", "java.util.Set"},
        {"tk.zwander.common.tools.Request", "retrieveBinaryFileInfo", "java.lang.String", "java.lang.String", "java.lang.String", "java.lang.String", "boolean",
            "kotlin.jvm.functions.Function2", "kotlin.jvm.functions.Function3", "kotlin.jvm.functions.Function2", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.tools.Request", "createBinaryInit", "java.lang.String", "java.lang.String", "java.lang.String", "java.lang.String", "java.lang.String", "boolean"},
        {"tk.zwander.common.data.BinaryFileInfo", "getPath"},
        {"tk.zwander.common.data.BinaryFileInfo", "getFileName"},
        {"tk.zwander.common.data.BinaryFileInfo", "getSize"},
        {"tk.zwander.common.data.BinaryFileInfo", "getCrc32"},
        {"tk.zwander.common.data.BinaryFileInfo", "getV4Key"},
        {"tk.zwander.common.data.BinaryFileInfo", "getFwVer"},
        {"tk.zwander.common.data.BinaryFileInfo", "getModelType"},
        {"tk.zwander.common.tools.IFusClient", "#Companion"},
        {"tk.zwander.common.tools.IFusClient$Companion", "getNonce", "boolean", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.tools.IFusClient$Companion", "selectClientAndMakeRequest", "tk.zwander.common.tools.IFusClient$IRequest", "java.lang.String", "java.lang.String", "boolean", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.tools.IFusClient$Companion", "downloadFile", "boolean", "java.lang.String", "long", "long", "dev.zwander.kotlin.file.IPlatformFile", "kotlin.jvm.functions.Function4", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.tools.FusClient$Request", "#BINARY_INIT"},
        {"tk.zwander.common.tools.CryptUtils", "checkCrc32", "kotlinx.io.Source", "long", "long", "kotlin.jvm.functions.Function4", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.tools.CryptUtils", "decryptProgress", "kotlinx.io.Source", "kotlinx.io.Sink", "[B", "long", "int", "kotlin.jvm.functions.Function4", "kotlin.coroutines.Continuation"},
        {"tk.zwander.common.tools.CryptUtils", "getV2Key", "java.lang.String", "java.lang.String", "java.lang.String"},
        {"tk.zwander.common.util.HttpClientUtilsKt", "getKetch"},
        {"com.linroid.ketch.core.Ketch", "start", "kotlin.coroutines.Continuation"},
        {"com.linroid.ketch.core.Ketch", "getTasks"},
        {"com.linroid.ketch.api.DownloadTask", "getRequest"},
        {"com.linroid.ketch.api.DownloadTask", "getState"},
        {"com.linroid.ketch.api.DownloadState$Completed", "getOutputPath"},
        {"com.linroid.ketch.api.DownloadTask", "remove", "boolean", "kotlin.coroutines.Continuation"},
        {"com.linroid.ketch.api.DownloadRequest", "getUrl"},
        {"dev.zwander.kotlin.file.PlatformFile", "<init>", "java.io.File"},
        {"kotlinx.io.CoreKt", "buffered", "kotlinx.io.RawSource"},
        {"kotlinx.io.CoreKt", "buffered", "kotlinx.io.RawSink"},
        {"kotlinx.io.JvmCoreKt", "asSource", "java.io.InputStream"},
        {"kotlinx.io.JvmCoreKt", "asSink", "java.io.OutputStream"},
    };

    public static void main(String[] args) {
        json = new PrintStream(new FileOutputStream(FileDescriptor.out), true, StandardCharsets.UTF_8);
        System.setOut(System.err); // Bifrost prints to stdout; keep that channel JSON only
        int code;
        try {
            code = run(args);
        } catch (Throwable t) {
            error(null, describe(t));
            code = 1;
        }
        json.flush();
        System.exit(code);
    }

    static int run(String[] a) throws Throwable {
        String cmd = a.length == 0 ? "" : a[0];
        switch (cmd) {
            case "version-check":
            case "--version-check":
                return versionCheck();
            case "latest":
                need(a, 3);
                return BridgeEngine.latest(a[1], a[2]);
            case "imei":
                need(a, 3);
                return BridgeEngine.imei(a[1], a[2]);
            case "download":
                need(a, 5);
                return BridgeEngine.download(a[1], a[2], a[3], new java.io.File(a[4]));
            default:
                error("usage", "usage: BifrostBridge version-check | latest MODEL REGION | imei MODEL REGION"
                        + " | download MODEL REGION VERSION OUTDIR");
                return 1;
        }
    }

    static void need(String[] a, int n) {
        if (a.length != n) throw new IllegalArgumentException(a[0] + " takes " + (n - 1) + " arguments");
    }

    static int versionCheck() {
        ClassLoader loader = BifrostBridge.class.getClassLoader();
        List<String> missing = new ArrayList<>();
        for (String[] u : USED) {
            String label = u[0] + (u[1].isEmpty() ? "" : "." + u[1].replace("#", ""));
            try {
                Class<?> c = Class.forName(u[0], false, loader);
                if (u[1].isEmpty()) continue;
                if (u[1].startsWith("#")) {
                    c.getField(u[1].substring(1));
                    continue;
                }
                Class<?>[] params = new Class<?>[u.length - 2];
                for (int i = 2; i < u.length; i++) params[i - 2] = type(u[i], loader);
                if (u[1].equals("<init>")) c.getConstructor(params);
                else c.getMethod(u[1], params);
            } catch (ReflectiveOperationException | LinkageError e) {
                missing.add(label);
            }
        }
        if (missing.isEmpty()) emit("result", "ok", true);
        else emit("result", "ok", false, "missing", missing);
        return 0;
    }

    static Class<?> type(String name, ClassLoader loader) throws ClassNotFoundException {
        switch (name) {
            case "boolean": return boolean.class;
            case "int": return int.class;
            case "long": return long.class;
            case "[B": return byte[].class;
            default: return Class.forName(name, false, loader);
        }
    }

    // --- JSON lines ---------------------------------------------------------

    static void emit(String event, Object... kv) {
        StringBuilder sb = new StringBuilder("{\"event\":").append(quote(event));
        for (int i = 0; i + 1 < kv.length; i += 2) {
            sb.append(',').append(quote(String.valueOf(kv[i]))).append(':').append(value(kv[i + 1]));
        }
        sb.append('}');
        synchronized (EMIT_LOCK) {
            json.println(sb);
            json.flush();
        }
    }

    static void error(String code, String message) {
        if (code == null) emit("error", "message", message);
        else emit("error", "code", code, "message", message);
    }

    static String value(Object v) {
        if (v == null) return "null";
        if (v instanceof Boolean || v instanceof Integer || v instanceof Long) return v.toString();
        if (v instanceof Double || v instanceof Float) {
            double d = ((Number) v).doubleValue();
            return Double.isFinite(d) ? Double.toString(d) : "0";
        }
        if (v instanceof List<?> list) {
            StringBuilder sb = new StringBuilder("[");
            for (Object o : list) {
                if (sb.length() > 1) sb.append(',');
                sb.append(value(o));
            }
            return sb.append(']').toString();
        }
        if (v instanceof Map<?, ?>) throw new IllegalArgumentException("maps are not supported");
        return quote(v.toString());
    }

    static String quote(String s) {
        StringBuilder sb = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) sb.append(String.format("\\u%04x", (int) c));
                    else sb.append(c);
            }
        }
        return sb.append('"').toString();
    }

    // Only an encrypted firmware zip is fetched, and its name becomes a file in OUTDIR: a plain
    // name (no path, not hidden) ending in .enc2 or .enc4. Tested without the network.
    static boolean encryptedFirmwareName(String name) {
        return name != null
                && (name.endsWith(".enc2") || name.endsWith(".enc4"))
                && name.length() > ".enc4".length()
                && !name.startsWith(".")
                && name.indexOf('/') < 0 && name.indexOf('\\') < 0;
    }

    static String describe(Throwable t) {
        while (t.getCause() != null && (t.getMessage() == null || t instanceof java.lang.reflect.InvocationTargetException)) {
            t = t.getCause();
        }
        String m = t.getMessage();
        return t.getClass().getSimpleName() + (m == null || m.isBlank() ? "" : ": " + m.strip());
    }
}

final class BridgeEngine {
    private static final long TAC_WAIT_MS = 30_000;
    private static final long PROGRESS_EVERY_MS = 250; // at most 4 progress lines a second
    private static final long PAUSE_WAIT_MS = 15_000;
    private static final long COMPLETE_POLL_MS = 2_000;

    private BridgeEngine() {}

    @SuppressWarnings("unchecked")
    static <T> T block(kotlin.jvm.functions.Function2<kotlinx.coroutines.CoroutineScope, kotlin.coroutines.Continuation<? super T>, Object> f)
            throws InterruptedException {
        return (T) kotlinx.coroutines.BuildersKt.runBlocking(kotlin.coroutines.EmptyCoroutineContext.INSTANCE, f);
    }

    /** Bifrost reports engine errors to Bugsnag; a headless bridge must not send anything. */
    static void muteCrashReports() {
        com.bugsnag.delivery.Delivery none = new com.bugsnag.delivery.Delivery() {
            @Override public void deliver(com.bugsnag.serialization.Serializer s, Object payload, Map<String, String> headers) {}
            @Override public void close() {}
        };
        com.bugsnag.Bugsnag b = tk.zwander.common.util.BugsnagUtils.INSTANCE.getBugsnag();
        b.setDelivery(none);
        b.setSessionDelivery(none);
        b.setAutoCaptureSessions(false);
    }

    // --- latest ---------------------------------------------------------------

    static int latest(String model, String region) throws Throwable {
        muteCrashReports();
        tk.zwander.common.data.FetchResult.VersionFetchResult r = block(
                (scope, cont) -> tk.zwander.common.tools.VersionFetch.INSTANCE.getLatestVersion(model, region, cont));
        String code = r.getVersionCode() == null ? "" : r.getVersionCode().strip();
        if (code.isEmpty()) {
            // Samsung answers an unknown model/CSC pair with AccessDenied, which Bifrost
            // reports as "Invalid CSC specified"; anything else (network, parsing) is a failure.
            Exception e = r.getError();
            if (e != null && !(e.getMessage() != null && e.getMessage().contains("Invalid CSC"))) {
                BifrostBridge.error(null, "update check failed for " + model + "/" + region + ": " + BifrostBridge.describe(e));
            } else {
                BifrostBridge.error("no_firmware", "no firmware for " + model + "/" + region);
            }
            return 1;
        }
        String[] p = code.split("/", -1);
        BifrostBridge.emit("result",
                "ap", p[0],
                "csc", p.length > 1 ? p[1] : "",
                "cp", p.length > 2 ? p[2] : "",
                "version", code,
                "android", r.getAndroidVersion() == null ? "" : r.getAndroidVersion());
        return 0;
    }

    // --- imei -----------------------------------------------------------------

    static List<String> imeis(String model) throws Throwable {
        var db = tk.zwander.common.data.imei.IMEIDatabase.INSTANCE;
        long until = System.currentTimeMillis() + TAC_WAIT_MS;
        while (db.getTacs().getValue().isEmpty() && System.currentTimeMillis() < until) Thread.sleep(100);
        java.util.Set<String> tacs = block((scope, cont) -> kotlinx.coroutines.flow.FlowKt.first(db.mapByModel(model), cont));
        if (tacs == null || tacs.isEmpty()) return List.of();
        return tk.zwander.common.data.imei.IMEIGenerator.INSTANCE.makeImeisForTacs(tacs);
    }

    static int imei(String model, String region) throws Throwable {
        muteCrashReports();
        List<String> list = imeis(model);
        if (list.isEmpty()) {
            BifrostBridge.error("no_imei", "Bifrost has no IMEI data (TAC) for " + model);
            return 1;
        }
        BifrostBridge.emit("result", "imei", list.get(0));
        return 0;
    }

    // --- download ---------------------------------------------------------------

    static final class Progress implements kotlin.jvm.functions.Function4<Long, Long, Long, kotlin.coroutines.Continuation<? super kotlin.Unit>, Object> {
        final String phase;
        long lastAt = 0;

        Progress(String phase) { this.phase = phase; }

        @Override public Object invoke(Long done, Long total, Long speed, kotlin.coroutines.Continuation<? super kotlin.Unit> cont) {
            long now = System.currentTimeMillis();
            if (now - lastAt >= PROGRESS_EVERY_MS || done.longValue() >= total.longValue()) {
                lastAt = now;
                BifrostBridge.emit("progress", "phase", phase, "done", done, "total", total, "speed", speed.doubleValue());
            }
            return kotlin.Unit.INSTANCE;
        }
    }

    /** Bifrost's download manager (Ketch) task for this file, if it has one. */
    static com.linroid.ketch.api.DownloadTask ketchTask(String fusPath) {
        for (com.linroid.ketch.api.DownloadTask t : tk.zwander.common.util.HttpClientUtilsKt.getKetch().getTasks().getValue()) {
            String url = t.getRequest().getValue().getUrl();
            if (url != null && url.endsWith("file=" + fusPath)) return t;
        }
        return null;
    }

    static void forgetKetchTask(String fusPath) throws InterruptedException {
        com.linroid.ketch.api.DownloadTask t = ketchTask(fusPath);
        if (t != null) block((scope, cont) -> t.remove(false, cont));
    }

    static int download(String model, String region, String version, java.io.File outdir) throws Throwable {
        muteCrashReports();
        if (!outdir.isDirectory() && !outdir.mkdirs()) {
            BifrostBridge.error(null, "cannot create " + outdir);
            return 1;
        }
        List<String> imeis = imeis(model);
        if (imeis.isEmpty()) {
            BifrostBridge.error("no_imei", "Bifrost has no IMEI data (TAC) for " + model);
            return 1;
        }
        String imeiList = String.join("\n", imeis);
        // Bifrost calls onFinish with its status text, onVersionException when the build is not
        // served, and shouldReportError only for real failures (network, server, parsing).
        String[] finishMessage = {null};
        String[] versionMessage = {null};
        String[] failure = {null};
        tk.zwander.common.data.BinaryFileInfo info = block((scope, cont) -> tk.zwander.common.tools.Request.INSTANCE.retrieveBinaryFileInfo(
                version, model, region, imeiList, false,
                (message, c) -> { finishMessage[0] = message; return kotlin.Unit.INSTANCE; },
                (versionError, fileInfo, c) -> { versionMessage[0] = BifrostBridge.describe(versionError); return kotlin.Unit.INSTANCE; },
                (e, c) -> { failure[0] = BifrostBridge.describe(e); return Boolean.FALSE; },
                cont));
        if (info == null) {
            String where = version + " for " + model + "/" + region;
            if (failure[0] != null) {
                BifrostBridge.error(null, "could not get the firmware file for " + where + ": " + failure[0].strip());
            } else if (versionMessage[0] != null || finishMessage[0] != null) {
                String why = versionMessage[0] != null ? versionMessage[0] : finishMessage[0];
                BifrostBridge.error("no_firmware", "firmware " + where + " is not available (" + why.strip() + ")");
            } else {
                BifrostBridge.error(null, "Bifrost returned no file information for " + where);
            }
            return 1;
        }
        String fileName = info.getFileName();
        // Only an encrypted firmware zip is fetched: its name decides the key and the output name.
        if (!BifrostBridge.encryptedFirmwareName(fileName)) {
            BifrostBridge.error("bad_file_name", "Samsung's server named the firmware file " + fileName
                    + ", not a plain .enc2/.enc4 file name; refusing to download it");
            return 1;
        }
        String fusPath = info.getPath() + fileName;
        java.io.File enc = new java.io.File(outdir, fileName);
        java.io.File zip = new java.io.File(outdir, fileName.replaceAll("\\.enc[24]$", ""));
        // Ketch preallocates the whole file, so its length says nothing about what arrived; a
        // finished download leaves this mark so a rerun (say, cancelled while decrypting) skips it.
        java.io.File downloaded = new java.io.File(outdir, fileName + ".downloaded");
        if (!(downloaded.isFile() && enc.length() == info.getSize())) {
            downloaded.delete();
            fetch(info, fusPath, enc, region);
            forgetKetchTask(fusPath);
            java.nio.file.Files.write(downloaded.toPath(), new byte[0]);
        }

        Long crc = info.getCrc32();
        if (crc != null) {
            Boolean ok;
            try (var src = kotlinx.io.CoreKt.buffered(kotlinx.io.JvmCoreKt.asSource(new java.io.FileInputStream(enc)))) {
                long length = enc.length();
                ok = block((scope, cont) -> tk.zwander.common.tools.CryptUtils.INSTANCE.checkCrc32(src, length, crc, new Progress("verify"), cont));
            }
            if (!Boolean.TRUE.equals(ok)) {
                downloaded.delete();
                enc.delete();
                BifrostBridge.error("crc", "the downloaded file failed its CRC check and was deleted; download again");
                return 1;
            }
        }

        byte[] key = fileName.endsWith(".enc2")
                ? tk.zwander.common.tools.CryptUtils.INSTANCE.getV2Key(version, model, region).getFirst()
                : info.getV4Key().getFirst();
        java.io.File part = new java.io.File(outdir, zip.getName() + ".part");
        try (var src = kotlinx.io.CoreKt.buffered(kotlinx.io.JvmCoreKt.asSource(new java.io.FileInputStream(enc)));
             var sink = kotlinx.io.CoreKt.buffered(kotlinx.io.JvmCoreKt.asSink(new java.io.FileOutputStream(part)))) {
            long length = enc.length();
            // decryptProgress flushes and closes the sink itself; a flush after it throws
            // "Sink is closed" (seen on the first full run). Closing again here is a no-op.
            block((scope, cont) -> tk.zwander.common.tools.CryptUtils.INSTANCE.decryptProgress(src, sink, key, length, 0x300000, new Progress("decrypt"), cont));
        }
        java.nio.file.Files.move(part.toPath(), zip.toPath(), java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        enc.delete();
        downloaded.delete();
        BifrostBridge.emit("result", "path", zip.getAbsolutePath());
        return 0;
    }

    /** Bifrost's own download: nonce, BINARY_INIT, then Ketch's segmented download. */
    static void fetch(tk.zwander.common.data.BinaryFileInfo info, String fusPath, java.io.File enc, String region) throws Throwable {
        String fileName = info.getFileName();
        String nonce = block((scope, cont) -> tk.zwander.common.tools.IFusClient.Companion.getNonce(false, cont));
        String init = tk.zwander.common.tools.Request.INSTANCE.createBinaryInit(
                fileName, nonce, info.getFwVer(), info.getModelType(), region, false);
        block((scope, cont) -> tk.zwander.common.tools.IFusClient.Companion.selectClientAndMakeRequest(
                tk.zwander.common.tools.FusClient.Request.BINARY_INIT, init, null, true, cont));

        // Ketch keeps the segments of a paused download in Bifrost's ketch.db; start() loads
        // them so downloadFile resumes. On SIGTERM we cancel, Bifrost pauses the task, we exit.
        block((scope, cont) -> tk.zwander.common.util.HttpClientUtilsKt.getKetch().start(cont));
        // An earlier run may have finished the transfer and then been stopped before it could
        // record that (see the wait below): Ketch still lists the task as completed.
        if (ketchCompleted(fusPath, enc)) return;
        kotlinx.coroutines.Job[] job = {null};
        java.util.concurrent.CountDownLatch downloadDone = new java.util.concurrent.CountDownLatch(1);
        Thread pauseOnExit = new Thread(() -> {
            if (job[0] != null) job[0].cancel(null);
            try {
                downloadDone.await(PAUSE_WAIT_MS, java.util.concurrent.TimeUnit.MILLISECONDS);
            } catch (InterruptedException ignored) {
            }
        });
        Runtime.getRuntime().addShutdownHook(pauseOnExit);
        // Bifrost's downloadFile can stay suspended after Ketch has finished the file (seen on
        // the first full 20.6 GB run: task COMPLETED, every thread idle, no return). So it runs
        // on its own thread and this one also watches Ketch's task state; the CRC check that
        // follows is what proves the file, not downloadFile returning.
        Throwable[] failure = {null};
        long size = info.getSize();
        Thread downloader = new Thread(() -> {
            try {
                block((scope, cont) -> {
                    job[0] = kotlinx.coroutines.JobKt.getJob(scope.getCoroutineContext());
                    return tk.zwander.common.tools.IFusClient.Companion.downloadFile(
                            false, fusPath, enc.length(), size, new dev.zwander.kotlin.file.PlatformFile(enc), new Progress("download"), cont);
                });
            } catch (Throwable t) {
                failure[0] = t;
            } finally {
                downloadDone.countDown();
            }
        }, "bridge-download");
        downloader.setDaemon(true);
        downloader.start();
        boolean completed = false;
        while (!downloadDone.await(COMPLETE_POLL_MS, java.util.concurrent.TimeUnit.MILLISECONDS)) {
            if (ketchCompleted(fusPath, enc)) {
                completed = true;
                break;
            }
        }
        Runtime.getRuntime().removeShutdownHook(pauseOnExit);
        if (!completed && failure[0] != null) throw failure[0];
    }

    /** True when Ketch reports the task for this file as completed, at this file's path. */
    static boolean ketchCompleted(String fusPath, java.io.File enc) throws java.io.IOException {
        com.linroid.ketch.api.DownloadTask t = ketchTask(fusPath);
        if (t == null) return false;
        if (!(t.getState().getValue() instanceof com.linroid.ketch.api.DownloadState.Completed done)) return false;
        return new java.io.File(done.getOutputPath()).getCanonicalPath().equals(enc.getCanonicalPath());
    }
}
