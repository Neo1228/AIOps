package aiops.target.chat.evidence.api;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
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

    /** evidence.json의 metrics.png·trace.png를 상대 URL로 반환. 최신 생성 시각 우선. */
    @GetMapping("/latest")
    public Map<String, Object> latest() {
        Path latest = latestManifest().orElseThrow(() -> new ResponseStatusException(HttpStatus.NOT_FOUND));
        try {
            String text = Files.readString(latest);
            String relative = root.relativize(latest.getParent()).toString().replace('\\', '/');
            return Map.of(
                    "generated_at",
                    field(text, "generated_at"),
                    "trace_id",
                    field(text, "trace_id"),
                    "metrics_url",
                    "/v1/evidence/" + relative + "/metrics.png",
                    "trace_url",
                    "/v1/evidence/" + relative + "/trace.png");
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
                .cacheControl(CacheControl.noCache())
                .body(new FileSystemResource(target));
    }

    private Optional<Path> latestManifest() {
        if (!Files.isDirectory(root)) return Optional.empty();
        try (var paths = Files.walk(root, 2)) {
            return paths.filter(path -> path.getFileName().toString().equals("evidence.json"))
                    .max(Comparator.comparingLong(path -> path.toFile().lastModified()));
        } catch (IOException error) {
            return Optional.empty();
        }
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
