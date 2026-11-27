package aiops.target.orchestrator.agent.infrastructure;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentDefinitionRepository;
import aiops.target.orchestrator.agent.domain.AgentId;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

/** 테스트 대역 에이전트 정의 저장소 (메모리). */
public final class InMemoryAgentDefinitionRepository implements AgentDefinitionRepository {

    private final Map<AgentId, AgentDefinition> definitions = new ConcurrentHashMap<>();

    public AgentDefinition put(AgentDefinition definition) {
        definitions.put(definition.id(), definition);
        return definition;
    }

    @Override
    public Optional<AgentDefinition> findById(AgentId id) {
        return Optional.ofNullable(definitions.get(id));
    }
}
