package aiops.target.llmgateway.invocation.infrastructure;

import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.UUID;

/** SQS 메시지 본문: contracts/events/model-usage-recorded.v1.schema.json 형식. */
record ModelUsageRecordedMessage(
        @JsonProperty("event_id") UUID eventId,
        @JsonProperty("event_type") String eventType,
        @JsonProperty("schema_version") int schemaVersion,
        @JsonProperty("occurred_at") String occurredAt,
        @JsonProperty("producer") String producer,
        @JsonProperty("payload") Payload payload) {

    record Payload(
            @JsonProperty("invocation_id") UUID invocationId,
            @JsonProperty("run_id") UUID runId,
            @JsonProperty("reservation_id") UUID reservationId,
            @JsonProperty("workspace_id") UUID workspaceId,
            @JsonProperty("request_model") String requestModel,
            @JsonProperty("response_model") String responseModel,
            @JsonProperty("input_tokens") long inputTokens,
            @JsonProperty("output_tokens") long outputTokens) {}

    static ModelUsageRecordedMessage from(ModelUsageRecorded event) {
        return new ModelUsageRecordedMessage(
                event.eventId(),
                ModelUsageRecorded.EVENT_TYPE,
                ModelUsageRecorded.SCHEMA_VERSION,
                event.occurredAt().toString(),
                ModelUsageRecorded.PRODUCER,
                new Payload(
                        event.invocationId().value(),
                        event.runId().value(),
                        event.reservationId().value(),
                        event.workspaceId().value(),
                        event.requestModel().value(),
                        event.responseModel(),
                        event.usage().inputTokens(),
                        event.usage().outputTokens()));
    }
}
