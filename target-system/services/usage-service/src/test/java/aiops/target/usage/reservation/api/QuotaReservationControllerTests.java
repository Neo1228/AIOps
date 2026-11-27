package aiops.target.usage.reservation.api;

import static org.hamcrest.Matchers.matchesPattern;
import static org.hamcrest.Matchers.nullValue;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.usage.config.InMemoryApplicationConfiguration;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;
import org.springframework.test.web.servlet.request.MockHttpServletRequestBuilder;

@WebMvcTest(QuotaReservationController.class)
@Import(InMemoryApplicationConfiguration.class)
class QuotaReservationControllerTests {

    private static final String UUID_PATTERN = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

    @Autowired
    MockMvc mockMvc;

    @Autowired
    InMemoryTokenQuotaRepository tokenQuotas;

    WorkspaceId workspace;
    String key1;
    String key2;

    /** 테스트 간 메모리 저장소 공유 → 워크스페이스·멱등 키를 테스트마다 새로 생성. */
    @BeforeEach
    void setUp() {
        workspace = new WorkspaceId(UUID.randomUUID());
        key1 = "key-" + UUID.randomUUID();
        key2 = "key-" + UUID.randomUUID();
        tokenQuotas.put(new TokenQuota(
                workspace,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(1_000),
                TokenCount.ZERO,
                TokenCount.ZERO));
    }

    private String reserveBody(UUID workspaceId, UUID runId, long tokens) {
        return """
                {"workspace_id": "%s", "run_id": "%s", "requested_tokens": %d}
                """.formatted(workspaceId, runId, tokens);
    }

    private ResultActions reserve(String key, String body) throws Exception {
        return mockMvc.perform(json(post("/v1/quota-reservations").header("Idempotency-Key", key), body));
    }

    private static MockHttpServletRequestBuilder json(MockHttpServletRequestBuilder builder, String body) {
        return builder.contentType(MediaType.APPLICATION_JSON).content(body);
    }

    private String reserveAndGetId(long tokens) throws Exception {
        String location = reserve(
                        UUID.randomUUID().toString(), reserveBody(workspace.value(), UUID.randomUUID(), tokens))
                .andExpect(status().isCreated())
                .andReturn()
                .getResponse()
                .getHeader("Location");
        return location.substring(location.lastIndexOf('/') + 1);
    }

    private static void expectProblem(ResultActions result, int status, String code, String category) throws Exception {
        result.andExpect(status().is(status))
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.type").value("about:blank"))
                .andExpect(jsonPath("$.status").value(status))
                .andExpect(jsonPath("$.code").value(code))
                .andExpect(jsonPath("$.category").value(category))
                .andExpect(jsonPath("$.request_id").exists());
    }

    @Test
    void reserveReturnsCreatedReservationWithLocation() throws Exception {
        UUID runId = UUID.randomUUID();

        reserve(key1, reserveBody(workspace.value(), runId, 400))
                .andExpect(status().isCreated())
                .andExpect(header().string("Location", matchesPattern("/v1/quota-reservations/" + UUID_PATTERN)))
                .andExpect(header().exists("X-Request-Id"))
                .andExpect(jsonPath("$.reservation_id").value(matchesPattern(UUID_PATTERN)))
                .andExpect(jsonPath("$.workspace_id").value(workspace.toString()))
                .andExpect(jsonPath("$.run_id").value(runId.toString()))
                .andExpect(jsonPath("$.status").value("RESERVED"))
                .andExpect(jsonPath("$.reserved_tokens").value(400))
                .andExpect(jsonPath("$.used_tokens").value(0))
                .andExpect(jsonPath("$.created_at").value("2026-11-27T10:00:00Z"))
                .andExpect(jsonPath("$.expires_at").value("2026-11-27T10:05:00Z"))
                .andExpect(jsonPath("$.closed_at").value(nullValue()));
    }

    @Test
    void repeatedReserveWithSameKeyAndBodyReturnsSameReservation() throws Exception {
        String body = reserveBody(workspace.value(), UUID.randomUUID(), 400);
        String first = reserve(key1, body).andReturn().getResponse().getContentAsString();

        reserve(key1, body).andExpect(status().isCreated()).andExpect(content().json(first));
    }

    @Test
    void reserveWithReusedKeyAndDifferentBodyIsRejected() throws Exception {
        UUID runId = UUID.randomUUID();
        reserve(key1, reserveBody(workspace.value(), runId, 400)).andExpect(status().isCreated());

        expectProblem(
                reserve(key1, reserveBody(workspace.value(), runId, 500)),
                422,
                "IDEMPOTENCY_KEY_REUSED",
                "POLICY_REJECTION");
    }

    @Test
    void reserveBeyondRemainingQuotaReturnsTooManyRequestsProblem() throws Exception {
        reserve(key1, reserveBody(workspace.value(), UUID.randomUUID(), 900)).andExpect(status().isCreated());

        ResultActions result = mockMvc.perform(json(
                post("/v1/quota-reservations").header("Idempotency-Key", key2).header("X-Request-Id", "req-123"),
                reserveBody(workspace.value(), UUID.randomUUID(), 101)));

        expectProblem(result, 429, "QUOTA_EXCEEDED", "POLICY_REJECTION");
        result.andExpect(jsonPath("$.title").value("Too Many Requests"))
                .andExpect(jsonPath("$.detail").value("workspace quota exceeded"))
                .andExpect(jsonPath("$.instance").value("/v1/quota-reservations"))
                .andExpect(jsonPath("$.request_id").value("req-123"))
                .andExpect(header().string("X-Request-Id", "req-123"));
    }

    @Test
    void reserveForUnknownWorkspaceIsNotFound() throws Exception {
        expectProblem(
                reserve(key1, reserveBody(UUID.randomUUID(), UUID.randomUUID(), 1)),
                404,
                "WORKSPACE_NOT_FOUND",
                "POLICY_REJECTION");
    }

    @Test
    void reserveWithoutIdempotencyKeyIsInvalid() throws Exception {
        ResultActions result = mockMvc.perform(
                json(post("/v1/quota-reservations"), reserveBody(workspace.value(), UUID.randomUUID(), 1)));

        expectProblem(result, 400, "INVALID_REQUEST", "POLICY_REJECTION");
    }

    @Test
    void reserveWithTooLongIdempotencyKeyIsInvalid() throws Exception {
        expectProblem(
                reserve("k".repeat(129), reserveBody(workspace.value(), UUID.randomUUID(), 1)),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }

    @Test
    void reserveWithInvalidBodyIsInvalid() throws Exception {
        String zeroTokens = reserveBody(workspace.value(), UUID.randomUUID(), 0);
        String missingRun = """
                {"workspace_id": "%s", "requested_tokens": 1}
                """.formatted(workspace);
        String unknownField = """
                {"workspace_id": "%s", "run_id": "%s", "requested_tokens": 1, "priority": 1}
                """.formatted(workspace, UUID.randomUUID());
        String notUuid = """
                {"workspace_id": "abc", "run_id": "%s", "requested_tokens": 1}
                """.formatted(UUID.randomUUID());

        for (String body : new String[] {zeroTokens, missingRun, unknownField, notUuid, "{"}) {
            expectProblem(reserve(UUID.randomUUID().toString(), body), 400, "INVALID_REQUEST", "POLICY_REJECTION");
        }
    }

    @Test
    void captureRecordsInputPlusOutputTokens() throws Exception {
        String id = reserveAndGetId(400);

        mockMvc.perform(json(
                        post("/v1/quota-reservations/{id}/capture", id),
                        "{\"input_tokens\": 100, \"output_tokens\": 50}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CAPTURED"))
                .andExpect(jsonPath("$.used_tokens").value(150))
                .andExpect(jsonPath("$.closed_at").value("2026-11-27T10:00:00Z"));
    }

    @Test
    void repeatedCaptureReturnsCurrentState() throws Exception {
        String id = reserveAndGetId(400);
        String capture = "{\"input_tokens\": 100, \"output_tokens\": 50}";
        mockMvc.perform(json(post("/v1/quota-reservations/{id}/capture", id), capture));

        mockMvc.perform(json(post("/v1/quota-reservations/{id}/capture", id), capture))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("CAPTURED"))
                .andExpect(jsonPath("$.used_tokens").value(150));
    }

    @Test
    void releaseReturnsReleasedReservation() throws Exception {
        String id = reserveAndGetId(400);

        mockMvc.perform(post("/v1/quota-reservations/{id}/release", id))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value("RELEASED"))
                .andExpect(jsonPath("$.used_tokens").value(0));
    }

    @Test
    void releaseAfterCaptureIsConflict() throws Exception {
        String id = reserveAndGetId(400);
        mockMvc.perform(
                json(post("/v1/quota-reservations/{id}/capture", id), "{\"input_tokens\": 1, \"output_tokens\": 1}"));

        expectProblem(
                mockMvc.perform(post("/v1/quota-reservations/{id}/release", id)),
                409,
                "ILLEGAL_STATUS_TRANSITION",
                "POLICY_REJECTION");
    }

    @Test
    void unknownReservationIsNotFound() throws Exception {
        expectProblem(
                mockMvc.perform(post("/v1/quota-reservations/{id}/release", UUID.randomUUID())),
                404,
                "RESERVATION_NOT_FOUND",
                "POLICY_REJECTION");
    }

    @Test
    void captureWithInvalidInputIsInvalid() throws Exception {
        String id = reserveAndGetId(400);

        expectProblem(
                mockMvc.perform(json(post("/v1/quota-reservations/{id}/capture", id), "{\"input_tokens\": -1}")),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
        expectProblem(
                mockMvc.perform(post("/v1/quota-reservations/{id}/release", "not-a-uuid")),
                400,
                "INVALID_REQUEST",
                "POLICY_REJECTION");
    }
}
