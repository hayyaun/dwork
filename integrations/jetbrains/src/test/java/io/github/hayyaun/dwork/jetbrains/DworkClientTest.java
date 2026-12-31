package io.github.hayyaun.dwork.jetbrains;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

final class DworkClientTest {
    @TempDir Path temp;

    private static String snapshot(String containerCounts) {
        return """
            {"schema_version":1,"scope":"registered","docker":{},"workspaces":[
            {"name":"alpha","path":"/tmp/alpha","status":"future_unknown_status",
             "directory_available":true,"temporary_locked":false,
             "members":[{"locked":false,"protected":true,"kept":false}],
             "containers":%s,"tasks":{"running":0,"unresolved":1}}
            ]}
            """.formatted(containerCounts);
    }

    @Test void schemaAndUnknownCountsRemainDistinct() throws Exception {
        var row = DworkClient.decode(snapshot("null")).getFirst();
        assertEquals("future_unknown_status", row.status());
        assertNull(row.containersRunning());
        assertNull(row.hostServicesTotal());
        assertTrue(row.protectedWorkspace());
        assertEquals(1, row.tasksUnresolved());
        assertEquals(0, DworkClient.decode(snapshot("{\"running\":0,\"total\":0}")).getFirst().containersTotal());
        assertThrows(IOException.class, () -> DworkClient.decode(snapshot("null").replace("\"schema_version\":1", "\"schema_version\":2")));
        assertThrows(IOException.class, () -> DworkClient.decode(snapshot("{\"running\":\"0\",\"total\":0}")));
        assertThrows(IOException.class, () -> DworkClient.decode(snapshot("{\"running\":0.5,\"total\":1}")));
    }

    @Test void fixedArgumentsAndExplicitActivationConsent() {
        assertEquals(List.of("up", "alpha", "--confirm-plan"), DworkClient.arguments(DworkClient.Action.START, "alpha"));
        assertEquals(List.of("switch", "alpha", "--confirm-plan"), DworkClient.arguments(DworkClient.Action.SWITCH, "alpha"));
        assertEquals(List.of("down", "alpha"), DworkClient.arguments(DworkClient.Action.STOP, "alpha"));
        assertThrows(IllegalArgumentException.class, () -> DworkClient.arguments(DworkClient.Action.STOP, "--group"));
        assertThrows(IllegalArgumentException.class, () -> DworkClient.arguments(DworkClient.Action.START, "alpha; whoami"));
    }

    @Test void exactPromptIdAndAtomicReply() throws Exception {
        String id = "a".repeat(32);
        Files.writeString(temp.resolve("prompt.json"), """
            {"pending":true,"id":"%s","prompt":"Review?"}
            """.formatted(id));
        var prompt = DworkClient.readPrompt(temp);
        assertNotNull(prompt);
        assertFalse(DworkClient.reply(temp, new DworkClient.Prompt("b".repeat(32), "Review?"), true));
        assertFalse(Files.exists(temp.resolve("reply.json")));
        assertTrue(DworkClient.reply(temp, prompt, false));
        String reply = Files.readString(temp.resolve("reply.json"));
        assertTrue(reply.contains(id));
        assertTrue(reply.contains("\"approve\":false"));
        Files.writeString(temp.resolve("prompt.json"), Files.readString(temp.resolve("prompt.json")).replace("true", "false"));
        assertFalse(DworkClient.reply(temp, prompt, true));
    }

    @Test void livePromptWaitsForOutputAndHandlesEachRequestIndividually() throws Exception {
        Path fake = executable("""
            #!/usr/bin/env python3
            import json, os, pathlib, sys, time
            if sys.argv[1:] == ['--version']:
                print('dwork 0.7.0'); sys.exit(0)
            assert sys.argv[1:] == ['up', 'alpha', '--confirm-plan']
            root = pathlib.Path(os.environ['DWORK_FRONTEND_DIR'])
            def publish(name, data):
                temp = root / (name + '.tmp')
                temp.write_text(json.dumps(data)); temp.replace(root / name)
            for index in range(2):
                token = str(index + 1) * 32
                label = 'Review?'
                publish('prompt.json', {'id':token, 'prompt':label, 'pending':True})
                time.sleep(.3)
                print('Fresh plan ' + str(index), flush=True)
                print(label + ' [waiting for frontend confirmation]', flush=True)
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    try:
                        reply = json.loads((root / 'reply.json').read_text())
                        if reply['id'] == token: break
                    except (OSError, ValueError): pass
                    time.sleep(.01)
                else: sys.exit(3)
                assert reply['approve'] == (index == 0)
                publish('prompt.json', {'id':token, 'prompt':label, 'pending':False})
            """);
        var client = DworkClient.connect(fake.toString(), temp, System.getenv());
        var seen = new ArrayList<String>();
        var answer = client.run(DworkClient.Action.START, "alpha", (prompt, plan) -> {
            assertTrue(plan.contains("Fresh plan " + seen.size()));
            seen.add(prompt.id());
            return CompletableFuture.completedFuture(seen.size() == 1);
        }, Duration.ofSeconds(5), Duration.ofSeconds(2));
        assertEquals(List.of("1".repeat(32), "2".repeat(32)), seen);
        assertEquals(0, answer.exitCode());
        assertTrue(answer.declined());
    }

    @Test void abandonedConfirmationDenies() throws Exception {
        Path fake = executable("""
            #!/usr/bin/env python3
            import json, os, pathlib, sys, time
            if sys.argv[1:] == ['--version']:
                print('dwork 0.7.0'); sys.exit(0)
            root = pathlib.Path(os.environ['DWORK_FRONTEND_DIR'])
            token = 'a' * 32
            (root / 'prompt.json').write_text(json.dumps({'id':token,'prompt':'Review?','pending':True}))
            print('Plan',flush=True); print('Review? [waiting for frontend confirmation]',flush=True)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                try:
                    reply = json.loads((root / 'reply.json').read_text())
                    if reply['id'] == token:
                        assert reply['approve'] is False; sys.exit(0)
                except (OSError,ValueError): pass
                time.sleep(.01)
            sys.exit(1)
            """);
        var client = DworkClient.connect(fake.toString(), temp, System.getenv());
        var future = new CompletableFuture<Boolean>();
        var answer = client.run(DworkClient.Action.SWITCH, "alpha", (prompt, plan) -> future,
                Duration.ofSeconds(5), Duration.ofMillis(300));
        assertTrue(answer.declined());
        assertEquals(0, answer.exitCode());
        assertFalse(future.get());
    }

    @Test void truncatedPlanFailsClosedWithoutDialog() throws Exception {
        Path fake = executable("""
            #!/usr/bin/env python3
            import json, os, pathlib, sys, time
            if sys.argv[1:] == ['--version']:
                print('dwork 0.7.0'); sys.exit(0)
            root = pathlib.Path(os.environ['DWORK_FRONTEND_DIR'])
            token = 'b' * 32
            print('x' * (2*1024*1024 + 5000),flush=True)
            (root / 'prompt.json').write_text(json.dumps({'id':token,'prompt':'Review?','pending':True}))
            print('Review? [waiting for frontend confirmation]',flush=True)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                try:
                    reply = json.loads((root / 'reply.json').read_text())
                    if reply['id'] == token:
                        assert reply['approve'] is False; sys.exit(0)
                except (OSError,ValueError): pass
                time.sleep(.01)
            sys.exit(1)
            """);
        var client = DworkClient.connect(fake.toString(), temp, System.getenv());
        AtomicInteger requests = new AtomicInteger();
        var result = client.run(DworkClient.Action.START, "alpha", (prompt, plan) -> {
            requests.incrementAndGet();
            return CompletableFuture.completedFuture(true);
        }, Duration.ofSeconds(5), Duration.ofSeconds(2));
        assertEquals(0, requests.get());
        assertEquals(0, result.exitCode());
        assertTrue(result.declined());
    }

    @Test void realCliHostOnlyInventoryAndDecline() throws Exception {
        Path lib = Path.of("../..", "lib", "dwork.py").toAbsolutePath().normalize();
        assertTrue(Files.exists(lib), "Run tests from integrations/jetbrains");
        Path project = Files.createDirectory(temp.resolve("alpha"));
        Files.writeString(project.resolve("dwork.yml"), "version: 1\nname: alpha\ncompose: {enabled: false}\n");
        Path state = temp.resolve("state");
        var env = new java.util.HashMap<>(System.getenv());
        env.put("XDG_STATE_HOME", state.toString());
        var register = new ProcessBuilder("python3", "-B", lib.toString(), "scan", "--add", project.toString());
        register.environment().putAll(env);
        var child = register.redirectErrorStream(true).start();
        String output = new String(child.getInputStream().readAllBytes());
        assertEquals(0, child.waitFor(), output);
        Path wrapper = executable("#!/usr/bin/env python3\nimport os,sys\nos.execvp('python3',['python3','-B'," +
                new com.google.gson.Gson().toJson(lib.toString()) +
                ",*sys.argv[1:]])\n");
        var client = DworkClient.connect(wrapper.toString(), temp, env);
        var workspaces = client.workspaces();
        assertEquals(1, workspaces.size());
        assertEquals("alpha", workspaces.getFirst().name());
        assertEquals("host_only", workspaces.getFirst().status());
        var selected = workspaces.getFirst();
        assertEquals(selected, client.recheckSelection(selected));
        var stale = new DworkClient.Workspace("alpha", temp.resolve("old-alpha"), true,
                selected.status(), false, 0, 0, 0, 0, null, null);
        assertThrows(IOException.class, () -> client.recheckSelection(stale));
        assertTrue(client.preview(DworkClient.Action.START, "alpha").contains("Start plan:"));
        var result = client.run(DworkClient.Action.START, "alpha", (prompt, plan) -> {
            assertTrue(plan.contains("Start plan:"));
            return CompletableFuture.completedFuture(false);
        });
        assertEquals(0, result.exitCode());
        assertTrue(result.declined());
        assertTrue(result.output().contains("Cancelled; nothing changed."));
        assertEquals(workspaces, client.workspaces());
    }

    private Path executable(String script) throws IOException {
        Path file = Files.createTempFile(temp, "dwork-", "");
        Files.writeString(file, script);
        Files.setPosixFilePermissions(file, PosixFilePermissions.fromString("rwx------"));
        return file;
    }
}
