package aiops.target.usage.reservation.api;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.reservation.domain.ModelUsageRecorded;
import java.time.Instant;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.MethodSource;
import tools.jackson.databind.json.JsonMapper;

/** 소비 측 본문 검사와 contracts/events/model-usage-recorded.v1.schema.json 판정의 일치 검증. */
class ModelUsageRecordedMessageTests {

    static final String VALID = """
            {
              "event_id": "0b6c2f5e-1d2a-4f0e-9a51-6f3d9b8e2c10",
              "event_type": "ModelUsageRecorded",
              "schema_version": 1,
              "occurred_at": "2026-11-27T09:00:00Z",
              "producer": "llm-gateway",
              "payload": {
                "invocation_id": "5e1f0c2a-7b3d-4c8e-9f10-2a3b4c5d6e7f",
                "run_id": "8a7b6c5d-4e3f-4a1b-8c2d-1e0f9a8b7c6d",
                "reservation_id": "1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f",
                "workspace_id": "9f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a",
                "request_model": "aiops-chat-small",
                "response_model": "qwen2.5:0.5b",
                "input_tokens": 120,
                "output_tokens": 45
              }
            }
            """;

    private final ModelUsageRecordedMessage message =
            new ModelUsageRecordedMessage(JsonMapper.builder().build());
    private final ModelUsageRecordedSchema schema = new ModelUsageRecordedSchema();

    @Test
    void validEventIsAcceptedBySchemaAndParser() {
        assertThat(schema.violations(VALID)).isEmpty();

        ModelUsageRecorded event = message.parse(VALID);

        assertThat(event.eventId().toString()).isEqualTo("0b6c2f5e-1d2a-4f0e-9a51-6f3d9b8e2c10");
        assertThat(event.occurredAt()).isEqualTo(Instant.parse("2026-11-27T09:00:00Z"));
        assertThat(event.reservationId().toString()).isEqualTo("1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f");
        assertThat(event.totalTokens()).isEqualTo(TokenCount.of(165));
    }

    @Test
    void additionalPayloadFieldIsAcceptedAsBackwardCompatible() {
        String extended = VALID.replace("\"output_tokens\": 45", "\"output_tokens\": 45, \"cached_tokens\": 3");

        assertThat(schema.violations(extended)).isEmpty();
        assertThat(message.parse(extended).outputTokens()).isEqualTo(TokenCount.of(45));
    }

    static Stream<String> invalidBodies() {
        return Stream.of(
                VALID.replace("\"event_type\": \"ModelUsageRecorded\"", "\"event_type\": \"ModelUsageUpdated\""),
                VALID.replace("\"schema_version\": 1", "\"schema_version\": 2"),
                VALID.replace("\"producer\": \"llm-gateway\"", "\"producer\": \"chat-api\""),
                VALID.replace("\"occurred_at\": \"2026-11-27T09:00:00Z\"", "\"occurred_at\": \"yesterday\""),
                VALID.replace("\"event_id\": \"0b6c2f5e-1d2a-4f0e-9a51-6f3d9b8e2c10\"", "\"event_id\": \"evt-1\""),
                VALID.replace("\"event_id\": \"0b6c2f5e-1d2a-4f0e-9a51-6f3d9b8e2c10\",", ""),
                VALID.replace("\"producer\": \"llm-gateway\",", "\"producer\": \"llm-gateway\", \"extra\": true,"),
                VALID.replace("\"input_tokens\": 120", "\"input_tokens\": -1"),
                VALID.replace("\"input_tokens\": 120", "\"input_tokens\": \"120\""),
                VALID.replace("\"input_tokens\": 120", "\"input_tokens\": 1.5"),
                VALID.replace("\"output_tokens\": 45", "\"output_tokens\": null"),
                VALID.replace("\"reservation_id\": \"1c2d3e4f-5a6b-4c7d-8e9f-0a1b2c3d4e5f\",", ""),
                VALID.replace("\"request_model\": \"aiops-chat-small\"", "\"request_model\": \"\""),
                VALID.replace(
                        "\"response_model\": \"qwen2.5:0.5b\"", "\"response_model\": \"" + "m".repeat(129) + "\""),
                "{\"event_id\": \"0b6c2f5e-1d2a-4f0e-9a51-6f3d9b8e2c10\"}",
                "[]",
                "\"ModelUsageRecorded\"");
    }

    @ParameterizedTest
    @MethodSource("invalidBodies")
    void contractViolationIsRejectedBySchemaAndParser(String body) {
        assertThat(schema.violations(body)).isNotEmpty();
        assertThatThrownBy(() -> message.parse(body)).isInstanceOf(InvalidModelUsageMessageException.class);
    }

    @Test
    void nonJsonBodyIsRejected() {
        assertThatThrownBy(() -> message.parse("not json {")).isInstanceOf(InvalidModelUsageMessageException.class);
        assertThatThrownBy(() -> message.parse("")).isInstanceOf(InvalidModelUsageMessageException.class);
    }
}
