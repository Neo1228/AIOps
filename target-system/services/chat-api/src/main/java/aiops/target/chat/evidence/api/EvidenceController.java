package aiops.target.chat.evidence.api;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.format.DateTimeParseException;
import java.util.Comparator;
import java.util.Map;
import java.util.Optional;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

/** 인프라 증거 PNG·최신 manifest 조회. 근거: ADR-0061. */
@RestController
@RequestMapping("/v1/evidence")
public class EvidenceController {

    private static final Pattern TEXT_FIELD = Pattern.compile("\"([a-z_]+)\"\\s*:\\s*\"([^\"]*)\"");

    private final Path root;

    public EvidenceController(
            @Value("${aiops.target.evidence.dir:${AIOPS_TARGET_EVIDENCE_DIR:docs/evidence}}") String directory) {
        this.root = Path.of(directory).toAbsolutePath().normalize();
    }

    /**
     * evidence.json의 metrics.png·trace.png를 상대 URL로 반환. 최신 생성 시각 우선.
     *
     * @param from ISO-8601 조회 시작. null이면 하한 없음
     * @param to ISO-8601 조회 끝. null이면 상한 없음
     */
    @GetMapping("/latest")
    public Map<String, Object> latest(
            @RequestParam(required = false) String from, @RequestParam(required = false) String to) {
        Instant lower = instant(from);
        Instant upper = instant(to);
        if (lower != null && upper != null && upper.isBefore(lower)) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "to must be after from");
        }
        Path latest = latestManifest(lower, upper).orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        try {
            String text = Files.readString(latest);
            String relative = root.relativize(latest.getParent()).toString().replace('\\', '/');
            Map<String, Object> response = new java.util.LinkedHashMap<>();
            response.put("generated_at", field(text, "generated_at"));
            response.put("trace_id", field(text, "trace_id"));
            response.put("dashboard_uid", field(text, "dashboard_uid"));
            response.put("dashboard_url", field(text, "dashboard_url"));
            response.put("trace_explore_url", field(text, "trace_explore_url"));
            response.put("panel_id", number(text, "panel_id"));
            response.put("panel_title", field(text, "panel_title"));
            response.put("panel_description", field(text, "panel_description"));
            response.put("panel_observation", field(text, "panel_observation"));
            response.put("trace_observation", field(text, "trace_observation"));
            response.put("from_ms", number(text, "from_ms"));
            response.put("to_ms", number(text, "to_ms"));
            long version = latest.toFile().lastModified();
            response.put("metrics_url", "/v1/evidence/" + relative + "/metrics.png?v=" + version);
            response.put("trace_url", "/v1/evidence/" + relative + "/trace.png?v=" + version);
            return response;
        } catch (IOException error) {
            throw new ResponseStatusException(HttpStatus.INTERNAL_SERVER_ERROR, "evidence manifest read failed", error);
        }
    }

    /** 증거 파일. 디렉터리 탈출·이미지 외 확장자 차단. */
    @GetMapping("/{*path}")
    public ResponseEntity<Resource> file(@PathVariable("path") String path) {
        String relative = path.startsWith("/") ? path.substring(1) : path;
        Path target = root.resolve(relative).normalize();
        if (!target.startsWith(root) || !Files.isRegularFile(target) || !allowed(target)) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        }
        MediaType type = target.toString().endsWith(".png") ? MediaType.IMAGE_PNG : MediaType.IMAGE_JPEG;
        return ResponseEntity.ok()
                .contentType(type)
                .cacheControl(CacheControl.noStore())
                .body(new FileSystemResource(target));
    }

    private Optional<Path> latestManifest(Instant lower, Instant upper) {
        if (!Files.isDirectory(root)) return Optional.empty();
        try (var paths = Files.walk(root, 2)) {
            return paths.filter(path -> path.getFileName().toString().equals("evidence.json"))
                    .filter(path -> inRange(path, lower, upper))
                    .max(Comparator.comparingLong(path -> path.toFile().lastModified()));
        } catch (IOException error) {
            return Optional.empty();
        }
    }

    private static boolean inRange(Path manifest, Instant lower, Instant upper) {
        if (lower == null && upper == null) return true;
        try {
            String text = Files.readString(manifest);
            long fromMs = number(text, "from_ms");
            long toMs = number(text, "to_ms");
            if (fromMs > 0 && toMs > 0) {
                long lowerMs = lower == null ? Long.MIN_VALUE : lower.toEpochMilli();
                long upperMs = upper == null ? Long.MAX_VALUE : upper.toEpochMilli();
                return fromMs <= upperMs && toMs >= lowerMs;
            }
            Instant generated = Instant.parse(field(text, "generated_at"));
            return (lower == null || !generated.isBefore(lower)) && (upper == null || !generated.isAfter(upper));
        } catch (IOException | DateTimeParseException error) {
            return false;
        }
    }

    private static Instant instant(String value) {
        if (value == null || value.isBlank()) return null;
        try {
            return Instant.parse(value);
        } catch (DateTimeParseException error) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "invalid ISO-8601 time");
        }
    }

    private static long number(String text, String name) {
        Matcher matcher = Pattern.compile("\"" + Pattern.quote(name) + "\"\\s*:\\s*(\\d+)")
                .matcher(text);
        return matcher.find() ? Long.parseLong(matcher.group(1)) : 0L;
    }

    private static String field(String text, String name) {
        Matcher matcher = TEXT_FIELD.matcher(text);
        while (matcher.find()) {
            if (matcher.group(1).equals(name)) return matcher.group(2);
        }
        return "";
    }

    private static boolean allowed(Path path) {
        String name = path.getFileName().toString().toLowerCase();
        return name.endsWith(".png") || name.endsWith(".jpg") || name.endsWith(".jpeg") || name.endsWith(".webp");
    }
}
