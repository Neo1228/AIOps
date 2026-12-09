package aiops.target.chat.evidence.api;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class EvidenceControllerTests {

    @TempDir
    Path root;

    MockMvc mockMvc;

    @BeforeEach
    void setUp() {
        mockMvc = MockMvcBuilders.standaloneSetup(new EvidenceController(root.toString()))
                .build();
    }

    @Test
    void servesLatestManifestAndPng() throws Exception {
        Path day = Files.createDirectories(root.resolve("2026-12-08"));
        Files.write(day.resolve("metrics.png"), new byte[] {(byte) 0x89, 'P', 'N', 'G'});
        Files.writeString(day.resolve("evidence.json"), """
                {"generated_at": "2026-12-08T00:00:00Z", "trace_id": "abc"}
                """);

        mockMvc.perform(get("/v1/evidence/latest"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.metrics_url")
                        .value(org.hamcrest.Matchers.matchesPattern("/v1/evidence/2026-12-08/metrics\\.png\\?v=\\d+")))
                .andExpect(jsonPath("$.trace_id").value("abc"));
        mockMvc.perform(get("/v1/evidence/2026-12-08/metrics.png"))
                .andExpect(status().isOk())
                .andExpect(content().contentType(MediaType.IMAGE_PNG));
    }

    @Test
    void filtersByIsoRange() throws Exception {
        Path older = Files.createDirectories(root.resolve("2026-12-07"));
        Files.writeString(older.resolve("evidence.json"), """
                {"generated_at": "2026-12-07T00:00:00Z", "trace_id": "old", "from_ms": 1796601600000, "to_ms": 1796605200000}
                """);
        Path newer = Files.createDirectories(root.resolve("2026-12-08"));
        Files.writeString(newer.resolve("evidence.json"), """
                {"generated_at": "2026-12-08T00:00:00Z", "trace_id": "new", "from_ms": 1796688000000, "to_ms": 1796691600000}
                """);

        mockMvc.perform(get("/v1/evidence/latest").param("from", "2026-12-08T00:00:00Z"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.trace_id").value("new"))
                .andExpect(jsonPath("$.from_ms").value(1796688000000L));
        mockMvc.perform(get("/v1/evidence/latest").param("to", "2026-12-07T12:00:00Z"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.trace_id").value("old"));
        mockMvc.perform(get("/v1/evidence/latest").param("from", "bad")).andExpect(status().isBadRequest());
    }

    @Test
    void rejectsTraversalAndNonImage() throws Exception {
        Files.writeString(root.resolve("notes.txt"), "x");
        mockMvc.perform(get("/v1/evidence/../secret.png")).andExpect(status().isNotFound());
        mockMvc.perform(get("/v1/evidence/notes.txt")).andExpect(status().isNotFound());
    }
}
