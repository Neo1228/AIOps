package aiops.target.chat.conversation.domain;

/** Agent Run 실행 포트 (agent-orchestrator, 프로세스 경계 밖 의존). 동기 호출, 종료 상태 도달까지 대기. */
public interface AgentOrchestrator {

    /**
     * Agent Run 생성·실행.
     *
     * @throws AgentRunRejectedException 하위 정책 거절 (에이전트·워크스페이스 부재, 쿼터 부족)
     * @throws AgentOrchestratorFailedException 하위 시스템 장애 (timeout, 연결 실패, 오류 응답)
     */
    AgentReply createAgentRun(AgentRunRequest request);
}
