package aiops.target.orchestrator.agent.domain;

import aiops.target.shared.kernel.AgentId;
import java.util.List;
import java.util.Objects;
import java.util.regex.Pattern;

/**
 * 에이전트 정의: 사용 모델 별칭, 시스템 프롬프트, 허용 툴, 최대 스텝 수, 쿼터 예약 토큰 수.
 *
 * @param id 에이전트 식별자
 * @param name 에이전트 이름 (span·로그의 {@code gen_ai.agent.name})
 * @param model llm-gateway 모델 별칭 (예: {@code aiops-chat-small})
 * @param systemPrompt 모든 모델 호출의 첫 SYSTEM 메시지
 * @param allowedTools 모델에 제공·실행 허용하는 툴 이름 목록. 목록 밖 툴 호출은 실행 거절
 * @param maxSteps Run 하나의 최대 스텝 수 (MODEL_CALL + TOOL_CALL). 초과 시 INCOMPLETE
 * @param maxOutputTokens 모델 호출 1회의 최대 출력 토큰 수
 * @param reservedTokens Run 시작 시 쿼터 예약 토큰 수 (예상 입력 + 출력, 가정값)
 */
public record AgentDefinition(
        AgentId id,
        String name,
        String model,
        String systemPrompt,
        List<String> allowedTools,
        int maxSteps,
        int maxOutputTokens,
        long reservedTokens) {

    private static final Pattern TOOL_NAME = Pattern.compile("[a-z0-9_\\-]{1,64}");

    public AgentDefinition {
        Objects.requireNonNull(id, "id must not be null");
        requireText(name, "name");
        requireText(model, "model");
        requireText(systemPrompt, "systemPrompt");
        allowedTools = List.copyOf(Objects.requireNonNull(allowedTools, "allowedTools must not be null"));
        for (String tool : allowedTools) {
            if (!TOOL_NAME.matcher(tool).matches()) {
                throw new IllegalArgumentException("tool name must match [a-z0-9_-]{1,64}: " + tool);
            }
        }
        if (maxSteps < 1) {
            throw new IllegalArgumentException("maxSteps must be >= 1: " + maxSteps);
        }
        if (maxOutputTokens < 1) {
            throw new IllegalArgumentException("maxOutputTokens must be >= 1: " + maxOutputTokens);
        }
        if (reservedTokens < 1) {
            throw new IllegalArgumentException("reservedTokens must be >= 1: " + reservedTokens);
        }
    }

    /** 툴 실행 허용 여부. */
    public boolean allowsTool(String toolName) {
        return allowedTools.contains(toolName);
    }

    private static void requireText(String value, String field) {
        Objects.requireNonNull(value, field + " must not be null");
        if (value.isBlank()) {
            throw new IllegalArgumentException(field + " must not be blank");
        }
    }
}
