package io.github.hayyaun.dwork.jetbrains;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;

import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.Reader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.time.Duration;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.regex.Pattern;

/** Local public CLI transport; contains no Docker, service or ownership rules. */
public final class DworkClient {
    private static final Pattern NAME = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.-]*");
    private static final Pattern ID = Pattern.compile("[a-f0-9]{32}");
    private static final Pattern VERSION = Pattern.compile("dwork\\s+(\\d+)\\.(\\d+)\\.(\\d+)");
    private static final int MAX_OUTPUT = 2 * 1024 * 1024;
    private static final String MARKER = " [waiting for frontend confirmation]";
    private static final Duration OBSERVATION_TIMEOUT = Duration.ofSeconds(20);

    public enum Action {
        START("up"), STOP("down"), SWITCH("switch");
        final String command;
        Action(String command) { this.command = command; }
    }

    public record Workspace(String name, Path path, boolean directoryAvailable, String status,
                            boolean protectedWorkspace, Integer containersRunning, Integer containersTotal,
                            int tasksRunning, int tasksUnresolved, Integer activeHostServices, Integer hostServicesTotal) { }

    public record Result(int exitCode, boolean declined, boolean preflightTimedOut, String output) { }

    public record Prompt(String id, String text) { }

    public interface Confirmation {
        /** Future completed by a human or denied on dismissal; false is the default. */
        CompletableFuture<Boolean> request(Prompt prompt, String plan);
    }

    private record Output(String stdout, String stderr) { }

    private final Path binary;
    private final Path home;
    private final Map<String, String> environment;

    private DworkClient(Path binary, Path home, Map<String, String> environment) {
        this.binary = binary;
        this.home = home;
        this.environment = Map.copyOf(environment);
    }

    public static DworkClient connect(String configured) throws IOException, InterruptedException {
        return connect(configured, Path.of(System.getProperty("user.home")), System.getenv());
    }

    static DworkClient connect(String configured, Path home, Map<String, String> env)
            throws IOException, InterruptedException {
        List<Path> candidates = new ArrayList<>();
        if (!configured.isBlank()) {
            Path path = Path.of(configured);
            if (!path.isAbsolute()) throw new IOException("Dwork executable must be an absolute path in application settings.");
            candidates.add(path);
        } else {
            for (String entry : env.getOrDefault("PATH", "").split(java.io.File.pathSeparator)) {
                if (entry.isBlank()) continue;
                Path directory = Path.of(entry);
                if (directory.isAbsolute()) candidates.add(directory.resolve("dwork"));
            }
            candidates.add(home.resolve(".local/bin/dwork"));
        }
        for (Path path : candidates) {
            if (Files.isRegularFile(path) && Files.isExecutable(path)) {
                var client = new DworkClient(path, home, env);
                var version = VERSION.matcher(client.collect(List.of("--version"), Duration.ofSeconds(5)).stdout().trim());
                if (!version.matches() || (Integer.parseInt(version.group(1)) == 0 && Integer.parseInt(version.group(2)) < 7))
                    throw new IOException("Dwork Workspaces requires Dwork 0.7.0 or newer.");
                return client;
            }
        }
        throw new IOException("Dwork executable unavailable. Install Dwork 0.7.0+, or set the application Dwork executable.");
    }

    static List<String> arguments(Action action, String name) {
        if (action == null || name == null || !NAME.matcher(name).matches())
            throw new IllegalArgumentException("Invalid Dwork workspace action.");
        return action == Action.STOP ? List.of(action.command, name)
                : List.of(action.command, name, "--confirm-plan");
    }

    private Process start(List<String> arguments, Path session) throws IOException {
        ArrayList<String> command = new ArrayList<>();
        command.add(binary.toString());
        command.addAll(arguments);
        var builder = new ProcessBuilder(command).directory(home.toFile());
        var env = builder.environment();
        env.clear();
        env.putAll(environment);
        env.remove("DWORK_FRONTEND_DIR");
        env.put("NO_COLOR", "1");
        env.put("PYTHONUNBUFFERED", "1");
        if (session != null) env.put("DWORK_FRONTEND_DIR", session.toString());
        Process process = builder.start();
        process.getOutputStream().close();
        return process;
    }

    public List<Workspace> workspaces() throws IOException, InterruptedException {
        return decode(collect(List.of("list", "--json"), OBSERVATION_TIMEOUT).stdout());
    }

    public Workspace recheckSelection(Workspace selected) throws IOException, InterruptedException {
        for (Workspace current : workspaces()) {
            if (current.name().equals(selected.name()) && current.path().equals(selected.path()))
                return current;
        }
        throw new IOException("Workspace registration changed or disappeared. Refresh and select it again.");
    }

    public String preview(Action action, String name) throws IOException, InterruptedException {
        var args = new ArrayList<>(arguments(action, name));
        args.add("--dry-run");
        var output = collect(args, OBSERVATION_TIMEOUT);
        return output.stdout() + output.stderr();
    }

    private Output collect(List<String> args, Duration timeout) throws IOException, InterruptedException {
        Process process = start(args, null);
        var capture = new Capture();
        Thread out = pump(process.getInputStream(), capture, true, false);
        Thread err = pump(process.getErrorStream(), capture, false, false);
        long deadline = System.nanoTime() + timeout.toNanos();
        try {
            while (process.isAlive() && !capture.tooLarge() && !capture.failed()
                    && System.nanoTime() < deadline) process.waitFor(50, TimeUnit.MILLISECONDS);
            if (process.isAlive()) throw new IOException(capture.tooLarge() ?
                    "Dwork observation exceeded the output limit." : "Dwork observation failed or timed out.");
            joinReaders(out, err, deadline);
            if (capture.tooLarge() || capture.failed()) throw new IOException("Dwork response is incomplete or too large.");
            var output = capture.output();
            if (process.exitValue() != 0) throw new IOException(output.stderr().isBlank() ?
                    output.stdout() : output.stderr());
            return output;
        } finally {
            if (process.isAlive()) process.destroyForcibly();
        }
    }

    static List<Workspace> decode(String text) throws IOException {
        try {
            JsonObject root = JsonParser.parseString(text).getAsJsonObject();
            if (count(root.get("schema_version")) != 1 || !string(root.get("scope")).equals("registered")
                    || !root.has("docker") || !root.get("docker").isJsonObject())
                throw new IllegalArgumentException("schema");
            Set<String> names = new HashSet<>();
            List<Workspace> rows = new ArrayList<>();
            for (JsonElement element : root.getAsJsonArray("workspaces")) {
                JsonObject row = element.getAsJsonObject();
                String name = string(row.get("name"));
                if (!NAME.matcher(name).matches() || !names.add(name)) throw new IllegalArgumentException("name");
                Path path = Path.of(string(row.get("path")));
                if (!path.isAbsolute()) throw new IllegalArgumentException("path");
                boolean protection = bool(row.get("temporary_locked"));
                for (JsonElement member : row.getAsJsonArray("members")) {
                    JsonObject item = member.getAsJsonObject();
                    // Read every field even when another flag is already true.
                    boolean locked = bool(item.get("locked"));
                    boolean protectedMember = bool(item.get("protected"));
                    boolean kept = bool(item.get("kept"));
                    protection = protection || locked || protectedMember || kept;
                }
                var containers = row.get("containers");
                Integer running = null, total = null;
                if (!containers.isJsonNull()) {
                    running = count(containers.getAsJsonObject().get("running"));
                    total = count(containers.getAsJsonObject().get("total"));
                    if (running > total) throw new IllegalArgumentException("counts");
                }
                Integer active = null, servicesTotal = null;
                if (row.has("host_services")) {
                    JsonArray services = row.getAsJsonArray("host_services");
                    active = 0; servicesTotal = services.size();
                    for (JsonElement service : services) {
                        String state = string(service.getAsJsonObject().get("state"));
                        switch (state) {
                            case "active" -> { if (active != null) active++; }
                            case "reloading", "activating", "deactivating", "inactive", "failed", "missing" -> { }
                            default -> active = null;
                        }
                    }
                }
                JsonObject tasks = row.getAsJsonObject("tasks");
                rows.add(new Workspace(name, path, bool(row.get("directory_available")),
                        string(row.get("status")), protection, running, total,
                        count(tasks.get("running")), count(tasks.get("unresolved")), active, servicesTotal));
            }
            return List.copyOf(rows);
        } catch (RuntimeException e) {
            throw new IOException("Invalid or unsupported Dwork status schema (expected version 1).", e);
        }
    }

    private static String string(JsonElement value) {
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isString())
            throw new IllegalArgumentException("string");
        return value.getAsString();
    }

    private static boolean bool(JsonElement value) {
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isBoolean())
            throw new IllegalArgumentException("boolean");
        return value.getAsBoolean();
    }

    private static int count(JsonElement value) {
        if (value == null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber())
            throw new IllegalArgumentException("count");
        int result = value.getAsBigDecimal().intValueExact();
        if (result < 0) throw new IllegalArgumentException("negative count");
        return result;
    }

    static Prompt readPrompt(Path session) {
        Path file = session.resolve("prompt.json");
        try {
            if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS) || Files.size(file) > 32_768) return null;
            JsonObject value = JsonParser.parseString(Files.readString(file)).getAsJsonObject();
            String id = string(value.get("id")), prompt = string(value.get("prompt"));
            if (bool(value.get("pending")) && ID.matcher(id).matches() && prompt.length() <= 16_000)
                return new Prompt(id, prompt);
        } catch (IOException | RuntimeException ignored) { }
        return null;
    }

    static boolean reply(Path session, Prompt expected, boolean approve) throws IOException {
        if (expected == null || !ID.matcher(expected.id()).matches() || !expected.equals(readPrompt(session))) return false;
        JsonObject json = new JsonObject();
        json.addProperty("id", expected.id());
        json.addProperty("approve", approve);
        Path temp = Files.createTempFile(session, ".reply-", ".tmp", PosixFilePermissions.asFileAttribute(
                PosixFilePermissions.fromString("rw-------")));
        try {
            Files.writeString(temp, json.toString());
            if (!expected.equals(readPrompt(session))) return false;
            Files.move(temp, session.resolve("reply.json"), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            return true;
        } finally {
            Files.deleteIfExists(temp);
        }
    }

    public Result run(Action action, String name, Confirmation confirmation) throws IOException, InterruptedException {
        return run(action, name, confirmation, Duration.ofSeconds(60), Duration.ofSeconds(115));
    }

    Result run(Action action, String name, Confirmation confirmation, Duration preflight, Duration consentTimeout)
            throws IOException, InterruptedException {
        List<String> args = arguments(action, name);
        Path session = Files.createTempDirectory("dwork-jetbrains-", PosixFilePermissions.asFileAttribute(
                PosixFilePermissions.fromString("rwx------")));
        Process process = null;
        boolean approved = false, declined = false, timedOut = false;
        var capture = new Capture();
        Set<String> answered = new HashSet<>();
        CompletableFuture<Boolean> activeAnswer = null;
        Thread out = null, err = null;
        try {
            process = start(args, session);
            out = pump(process.getInputStream(), capture, true, true);
            err = pump(process.getErrorStream(), capture, false, true);
            long deadline = System.nanoTime() + preflight.toNanos();
            while (process.isAlive()) {
                Prompt prompt = readPrompt(session);
                if (answered.isEmpty() && prompt == null && System.nanoTime() >= deadline) {
                    timedOut = true;
                    process.destroy();
                    if (!process.waitFor(2, TimeUnit.SECONDS)) process.destroyForcibly();
                    break;
                }
                // Prompt JSON appears before CLI flushes its complete plan and exact marker.
                if (prompt != null && !answered.contains(prompt.id()) && capture.takeMarker(prompt.text())) {
                    answered.add(prompt.id());
                    Thread.sleep(75); // allow separately drained stderr diagnostics to arrive
                    if (!process.isAlive() || !prompt.equals(readPrompt(session))) {
                        declined = true;
                        continue;
                    }
                    boolean approve = false;
                    if (!capture.tooLarge() && !capture.failed()) {
                        try {
                            activeAnswer = confirmation.request(prompt, capture.plan());
                            long consentDeadline = System.nanoTime() + consentTimeout.toNanos();
                            while (process.isAlive() && prompt.equals(readPrompt(session))
                                    && System.nanoTime() < consentDeadline && !capture.tooLarge() && !capture.failed()) {
                                try {
                                    approve = Boolean.TRUE.equals(activeAnswer.get(100, TimeUnit.MILLISECONDS));
                                    break;
                                } catch (TimeoutException ignored) { }
                            }
                        } catch (RuntimeException | ExecutionException ignored) {
                            approve = false;
                        } finally {
                            if (activeAnswer != null) activeAnswer.complete(false);
                            activeAnswer = null;
                        }
                    }
                    if (capture.tooLarge() || capture.failed()) approve = false;
                    boolean accepted = process.isAlive() && reply(session, prompt, approve);
                    if (accepted && approve) approved = true;
                    else declined = true;
                }
                process.waitFor(100, TimeUnit.MILLISECONDS);
            }
            process.waitFor();
            joinReaders(out, err, System.nanoTime() + Duration.ofSeconds(2).toNanos());
            return new Result(process.exitValue(), declined || timedOut || capture.expired()
                    || capture.failed() || capture.tooLarge() || (action != Action.STOP && !approved), timedOut, capture.plan());
        } finally {
            if (activeAnswer != null) activeAnswer.complete(false);
            // Once consent may have been given, the CLI owns the operation.
            // Preserve its private directory until process exit. Do not kill
            // it just because an IDE view or confirmation dialog was closed.
            if (process != null && process.isAlive()) {
                Process running = process;
                running.onExit().thenRun(() -> removeSession(session));
            } else {
                removeSession(session);
            }
        }
    }

    private static void removeSession(Path session) {
        try (var entries = Files.list(session)) {
            for (Path entry : entries.toList()) Files.deleteIfExists(entry);
            Files.deleteIfExists(session);
        } catch (IOException ignored) { }
    }

    private static Thread pump(InputStream stream, Capture capture, boolean stdout, boolean observeMarkers) {
        Thread thread = new Thread(() -> {
            try (Reader reader = new InputStreamReader(stream, StandardCharsets.UTF_8)) {
                char[] buffer = new char[4096];
                int length;
                while ((length = reader.read(buffer)) >= 0) capture.append(new String(buffer, 0, length), stdout, observeMarkers);
            } catch (IOException e) {
                capture.fail();
            }
        }, "Dwork output reader");
        thread.setDaemon(true);
        thread.start();
        return thread;
    }

    private static void joinReaders(Thread out, Thread err, long deadline) throws IOException, InterruptedException {
        for (Thread reader : List.of(out, err)) {
            long remaining = deadline - System.nanoTime();
            if (remaining <= 0 && reader.isAlive()) throw new IOException("Dwork output drain timed out.");
            reader.join(Math.max(1, TimeUnit.NANOSECONDS.toMillis(remaining)));
            if (reader.isAlive()) throw new IOException("Dwork output drain timed out.");
        }
    }

    private static final class Capture {
        private final StringBuilder stdout = new StringBuilder(), stderr = new StringBuilder(), plan = new StringBuilder();
        private final StringBuilder line = new StringBuilder();
        private final Map<String, Integer> markers = new HashMap<>();
        private boolean tooLarge, expired, failed;
        synchronized void append(String chunk, boolean fromStdout, boolean observeMarkers) {
            if (!tooLarge && plan.length() + chunk.length() > MAX_OUTPUT) tooLarge = true;
            if (!tooLarge) {
                int oldLength = plan.length();
                (fromStdout ? stdout : stderr).append(chunk);
                plan.append(chunk);
                if (plan.indexOf("Frontend confirmation expired; consent declined.", Math.max(0, oldLength - 80)) >= 0)
                    expired = true;
            }
            if (fromStdout && observeMarkers) {
                for (int i = 0; i < chunk.length(); i++) {
                    char ch = chunk.charAt(i);
                    if (ch == '\n') {
                        String value = line.toString();
                        if (value.endsWith("\r")) value = value.substring(0, value.length() - 1);
                        if (value.endsWith(MARKER))
                            markers.merge(value.substring(0, value.length() - MARKER.length()), 1, Integer::sum);
                        line.setLength(0);
                    } else {
                        // Bound individual lines too (the CLI prompt limit is 16K).
                        if (line.length() < 20_001) line.append(ch);
                    }
                }
            }
        }
        synchronized boolean takeMarker(String prompt) {
            int count = markers.getOrDefault(prompt, 0);
            if (count == 0) return false;
            if (count == 1) markers.remove(prompt);
            else markers.put(prompt, count - 1);
            return true;
        }
        synchronized boolean tooLarge() { return tooLarge; }
        synchronized boolean expired() { return expired; }
        synchronized boolean failed() { return failed; }
        synchronized void fail() { failed = true; }
        synchronized String plan() { return plan + (tooLarge ? "\n[Output exceeded limit; consent declined]\n" : ""); }
        synchronized Output output() { return new Output(stdout.toString(), stderr.toString()); }
    }
}
