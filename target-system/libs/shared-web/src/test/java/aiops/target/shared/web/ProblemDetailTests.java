package aiops.target.shared.web;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.json.JsonMapper;

class ProblemDetailTests {

    private final JsonMapper jsonMapper = JsonMapper.builder().build();

    private static ProblemDetail problem(String code) {
        return new ProblemDetail(
                ProblemDetail.ABOUT_BLANK,
                "Too Many Requests",
                429,
                "workspace quota exceeded",
                null,
                code,
                ErrorCategory.POLICY_REJECTION,
                null,
                null);
    }

    @Test
    void serializesRfc9457MembersAndSnakeCaseExtensions() {
        var problem = new ProblemDetail(
                ProblemDetail.ABOUT_BLANK,
                "Gateway Timeout",
                504,
                "upstream request timed out",
                "/v1/agent-runs/run-1",
                "UPSTREAM_TIMEOUT",
                ErrorCategory.SYSTEM_FAILURE,
                "req-1",
                "4bf92f3577b34da6a3ce929d0e0e4736");

        String json = jsonMapper.writeValueAsString(problem);

        assertThat(json)
                .isEqualTo("{\"type\":\"about:blank\",\"title\":\"Gateway Timeout\",\"status\":504,"
                        + "\"detail\":\"upstream request timed out\",\"instance\":\"/v1/agent-runs/run-1\","
                        + "\"code\":\"UPSTREAM_TIMEOUT\",\"category\":\"SYSTEM_FAILURE\","
                        + "\"request_id\":\"req-1\",\"trace_id\":\"4bf92f3577b34da6a3ce929d0e0e4736\"}");
    }

    @Test
    void omitsAbsentOptionalMembers() {
        String json = jsonMapper.writeValueAsString(problem("QUOTA_EXCEEDED"));

        assertThat(json).doesNotContain("instance", "request_id", "trace_id");
    }

    @Test
    void deserializesFromSnakeCase() {
        String json = "{\"type\":\"about:blank\",\"title\":\"Too Many Requests\",\"status\":429,"
                + "\"detail\":\"workspace quota exceeded\",\"code\":\"QUOTA_EXCEEDED\","
                + "\"category\":\"POLICY_REJECTION\"}";

        ProblemDetail parsed = jsonMapper.readValue(json, ProblemDetail.class);

        assertThat(parsed).isEqualTo(problem("QUOTA_EXCEEDED"));
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "Q", "quota_exceeded", "Quota_Exceeded", "QUOTA-EXCEEDED", "_QUOTA", "QUOTA_"})
    void rejectsCodeThatIsNotUpperSnake(String code) {
        assertThatThrownBy(() -> problem(code)).isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsCodeLongerThan63Chars() {
        assertThatThrownBy(() -> problem("A".repeat(64))).isInstanceOf(IllegalArgumentException.class);
    }

    @ParameterizedTest
    @ValueSource(ints = {200, 399, 600})
    void rejectsNonErrorStatus(int status) {
        assertThatThrownBy(() -> new ProblemDetail(
                        ProblemDetail.ABOUT_BLANK,
                        "OK",
                        status,
                        null,
                        null,
                        "INTERNAL_ERROR",
                        ErrorCategory.SYSTEM_FAILURE,
                        null,
                        null))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void rejectsMissingCategory() {
        assertThatThrownBy(() -> new ProblemDetail(
                        ProblemDetail.ABOUT_BLANK, "Bad Request", 400, null, null, "INVALID_MESSAGE", null, null, null))
                .isInstanceOf(NullPointerException.class);
    }

    @Test
    void problemMediaTypeIsRfc9457() {
        assertThat(ProblemDetail.CONTENT_TYPE).isEqualTo("application/problem+json");
    }
}
