package aiops.target.orchestrator.agent.domain;

import aiops.target.shared.kernel.AgentId;
import java.util.Optional;

/** 에이전트 정의 저장소 포트. */
public interface AgentDefinitionRepository {

    Optional<AgentDefinition> findById(AgentId id);
}
