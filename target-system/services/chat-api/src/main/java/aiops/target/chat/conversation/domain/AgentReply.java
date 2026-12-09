package aiops.target.chat.conversation.domain;

import java.util.Objects;

/** 종료된 Agent Run(COMPLETED·INCOMPLETE)의 출력. */
public record AgentReply(AgentRunId runId, String content, MessageError error) {

    public AgentReply {
        Objects.requireNonNull(runId, "runId must not be null");
        Objects.requireNonNull(content, "content must not be null");
    }

    /** 단계 한도 도달 후 최종 응답 1회 생성으로 얻은 부분 답변에 덧붙이는 안내 (사용자 표시 문구). */
    static final String STEP_LIMIT_NOTICE = "\n\n※ 단계 한도로 일부 항목은 조회하지 못했습니다. 남은 항목은 다시 요청해 주세요.";

    /** 출력 토큰 한도(OUTPUT_LIMIT_REACHED)로 잘린 답변에 덧붙이는 안내 (사용자 표시 문구). */
    static final String OUTPUT_LIMIT_NOTICE = "\n\n※ 응답이 길이 한도로 잘렸습니다. 이어서 요청하면 나머지를 답변합니다.";

    public static AgentReply completed(AgentRunId runId, String content) {
        return new AgentReply(runId, content, null);
    }

    /** 단계 한도(MAX_STEPS_EXCEEDED) 도달 후 생성한 부분 답변: 오류 없이 답변으로 저장, 미조회 안내 한 줄 덧붙임. */
    public static AgentReply stepLimited(AgentRunId runId, String partialContent) {
        return completed(runId, partialContent + STEP_LIMIT_NOTICE);
    }

    /** 출력 토큰 한도 도달로 잘린 답변: 오류 없이 답변으로 저장, 잘림 안내 덧붙임. */
    public static AgentReply outputLimited(AgentRunId runId, String truncatedContent) {
        return completed(runId, truncatedContent + OUTPUT_LIMIT_NOTICE);
    }

    /** 출력 없이 종료된 Run(단계 한도 초과): 메시지는 FAILED로 저장, HTTP는 201 유지. */
    public static AgentReply incomplete(AgentRunId runId, String reason) {
        String guidance = "MAX_STEPS_EXCEEDED".equals(reason)
                ? "agent step limit exceeded; split the request into smaller parts and retry"
                : "agent run incomplete: " + reason + "; adjust the request and retry";
        return new AgentReply(runId, "", MessageError.of(MessageErrorCode.AGENT_RUN_INCOMPLETE, guidance));
    }
}
