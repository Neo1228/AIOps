package aiops.target.usage.reservation.api;

import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.reservation.domain.AgentRunId;
import aiops.target.usage.reservation.domain.EventId;
import aiops.target.usage.reservation.domain.ModelInvocationId;
import aiops.target.usage.reservation.domain.ModelUsageRecorded;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Instant;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import tools.jackson.core.JacksonException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/**
 * SQS 메시지 본문 → {@link ModelUsageRecorded} 변환. contracts/events/model-usage-recorded.v1.schema.json 규칙의 직접 검사.
 *
 * <p>검사: 최상위 필드 집합(additionalProperties false), 필수 필드, const 값, UUID·date-time 형식, 토큰 수 0 이상 정수, 모델 이름 길이.
 * payload 추가 필드는 하위 호환 규칙에 따라 무시. 스키마 검증 라이브러리 대신 직접 검사: 런타임 의존 추가 없음 (ADR-0010).
 */
final class ModelUsageRecordedMessage {

    private static final Set<String> TOP_LEVEL_FIELDS =
            Set.of("event_id", "event_type", "schema_version", "occurred_at", "producer", "payload");
    private static final Pattern UUID_FORMAT =
            Pattern.compile("[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}");
    private static final int MODEL_NAME_MAX_LENGTH = 128;

    private final JsonMapper jsonMapper;

    ModelUsageRecordedMessage(JsonMapper jsonMapper) {
        this.jsonMapper = jsonMapper;
    }

    /**
     * 본문 해석과 계약 검사.
     *
     * @throws InvalidModelUsageMessageException JSON 아님 또는 계약 위반
     */
    ModelUsageRecorded parse(String body) {
        JsonNode root;
        try {
            root = jsonMapper.readTree(body);
        } catch (JacksonException e) {
            throw new InvalidModelUsageMessageException("body is not JSON");
        }
        if (root == null || !root.isObject()) {
            throw new InvalidModelUsageMessageException("body must be a JSON object");
        }
        for (String name : root.propertyNames()) {
            if (!TOP_LEVEL_FIELDS.contains(name)) {
                throw new InvalidModelUsageMessageException("unknown field: " + name);
            }
        }
        requireConstant(root, "event_type", ModelUsageRecorded.EVENT_TYPE);
        requireConstant(root, "producer", "llm-gateway");
        JsonNode version = required(root, "schema_version");
        if (!version.isIntegralNumber() || version.longValue() != 1) {
            throw new InvalidModelUsageMessageException("schema_version must be 1");
        }
        JsonNode payload = required(root, "payload");
        if (!payload.isObject()) {
            throw new InvalidModelUsageMessageException("payload must be an object");
        }
        modelName(payload, "request_model");
        modelName(payload, "response_model");
        return new ModelUsageRecorded(
                new EventId(uuid(root, "event_id")),
                timestamp(root, "occurred_at"),
                new ModelInvocationId(uuid(payload, "invocation_id")),
                new AgentRunId(uuid(payload, "run_id")),
                new ReservationId(uuid(payload, "reservation_id")),
                new WorkspaceId(uuid(payload, "workspace_id")),
                tokens(payload, "input_tokens"),
                tokens(payload, "output_tokens"));
    }

    private static JsonNode required(JsonNode node, String field) {
        JsonNode value = node.get(field);
        if (value == null || value.isNull()) {
            throw new InvalidModelUsageMessageException("missing field: " + field);
        }
        return value;
    }

    private static String text(JsonNode node, String field) {
        JsonNode value = required(node, field);
        if (!value.isString()) {
            throw new InvalidModelUsageMessageException(field + " must be a string");
        }
        return value.stringValue();
    }

    private static void requireConstant(JsonNode node, String field, String expected) {
        if (!expected.equals(text(node, field))) {
            throw new InvalidModelUsageMessageException(field + " must be " + expected);
        }
    }

    private static UUID uuid(JsonNode node, String field) {
        String value = text(node, field);
        if (!UUID_FORMAT.matcher(value).matches()) {
            throw new InvalidModelUsageMessageException(field + " must be a UUID");
        }
        return UUID.fromString(value);
    }

    private static Instant timestamp(JsonNode node, String field) {
        try {
            return OffsetDateTime.parse(text(node, field)).toInstant();
        } catch (DateTimeParseException e) {
            throw new InvalidModelUsageMessageException(field + " must be an ISO-8601 date-time with offset");
        }
    }

    private static TokenCount tokens(JsonNode node, String field) {
        JsonNode value = required(node, field);
        if (!value.isIntegralNumber() || !value.canConvertToLong() || value.longValue() < 0) {
            throw new InvalidModelUsageMessageException(field + " must be a non-negative integer");
        }
        return TokenCount.of(value.longValue());
    }

    private static void modelName(JsonNode node, String field) {
        int length = text(node, field).length();
        if (length < 1 || length > MODEL_NAME_MAX_LENGTH) {
            throw new InvalidModelUsageMessageException(field + " length must be 1.." + MODEL_NAME_MAX_LENGTH);
        }
    }
}
