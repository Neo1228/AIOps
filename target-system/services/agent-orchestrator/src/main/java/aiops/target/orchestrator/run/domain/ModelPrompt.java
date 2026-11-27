package aiops.target.orchestrator.run.domain;

import java.util.List;
import java.util.Objects;

/**
 * 모델 호출 요청 ({@code invokeModel}).
 *
 * @param workspaceId 워크스페이스
 * @param runId 실행
 * @param reservationId 쿼터 예약
 * @param model 모델 별칭
 * @param messages 대화 메시지 (첫 항목 SYSTEM)
 * @param tools 제공 툴. 빈 목록이면 미제공
 * @param maxOutputTokens 최대 출력 토큰 수
 */
public record ModelPrompt(
        WorkspaceId workspaceId,
        AgentRunId runId,
        ReservationId reservationId,
        String model,
        List<ModelMessage> messages,
        List<ModelTool> tools,
        int maxOutputTokens) {

    public ModelPrompt {
        Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(reservationId, "reservationId must not be null");
        Objects.requireNonNull(model, "model must not be null");
        messages = List.copyOf(Objects.requireNonNull(messages, "messages must not be null"));
        tools = List.copyOf(Objects.requireNonNull(tools, "tools must not be null"));
    }
}
