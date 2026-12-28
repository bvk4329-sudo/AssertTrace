import java.io.IOException;
import java.nio.file.*;
import java.util.*;
import java.util.function.Consumer;

/** Explicit named checks for Java 17+. Use one instance per sequential run. */
public final class AssertTrace {
    private final Map<String, Map<String, Integer>> cases = new LinkedHashMap<>();
    private boolean failed;
    private boolean running;

    public interface Check {
        void verify(String id, boolean result);
    }

    private void require(boolean ok) {
        if (!ok) {
            failed = true;
            throw new IllegalStateException("Invalid run or failed check");
        }
    }

    private void label(String id) {
        require(id != null && id.matches("[a-zA-Z0-9_.-]{1,120}"));
    }

    public void test(String name, List<String> checks, Consumer<Check> body) {
        label(name);
        require(!running && !cases.containsKey(name) && !checks.isEmpty());
        Map<String, Integer> counts = new LinkedHashMap<>();
        for (String id : checks) {
            label(id);
            require(counts.put(id, 0) == null);
        }
        running = true;
        try {
            body.accept((id, result) -> {
                require(running && !cases.containsKey(name) && counts.containsKey(id) && result);
                counts.put(id, counts.get(id) + 1);
            });
            cases.put(name, counts);
        } catch (RuntimeException | Error e) {
            failed = true;
            throw e;
        } finally {
            running = false;
        }
    }

    public void save(Path path) throws IOException {
        require(!running && !failed && !cases.isEmpty());
        StringJoiner all = new StringJoiner(",");
        cases.forEach((name, checks) -> {
            StringJoiner ids = new StringJoiner(",");
            checks.forEach((id, n) -> ids.add(
                "\"%s\":{\"line\":\"%s\",\"hits\":%d}".formatted(id, id, n)));
            all.add("\"%s\":{\"status\":\"passed\",\"checks\":{%s},\"unmapped\":0}".formatted(name,ids));
        });
        String data = """
            {"runs":[{"schema":1,"exit":0,"time":%d,"ambiguous":false,"runtime":"java","cases":{%s}}]}
            """.formatted(System.currentTimeMillis()/1000, all);
        Files.writeString(path, data, StandardOpenOption.CREATE_NEW);
    }
}
