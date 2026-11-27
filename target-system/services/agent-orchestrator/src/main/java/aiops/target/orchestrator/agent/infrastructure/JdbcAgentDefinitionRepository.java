package aiops.target.orchestrator.agent.infrastructure;

import aiops.target.orchestrator.agent.domain.AgentDefinition;
import aiops.target.orchestrator.agent.domain.AgentDefinitionRepository;
import aiops.target.orchestrator.agent.domain.AgentId;
import java.sql.Array;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** {@code agent_definition} 테이블 저장소 (읽기 전용, 정의 변경은 migration). */
@Repository
public class JdbcAgentDefinitionRepository implements AgentDefinitionRepository {

    private final JdbcClient jdbcClient;

    public JdbcAgentDefinitionRepository(JdbcClient jdbcClient) {
        this.jdbcClient = jdbcClient;
    }

    @Override
    public Optional<AgentDefinition> findById(AgentId id) {
        return jdbcClient
                .sql("""
                        SELECT agent_id, name, model, system_prompt, allowed_tools, max_steps, max_output_tokens,
                               reserved_tokens
                        FROM agent_definition
                        WHERE agent_id = :id
                        """)
                .param("id", id.value())
                .query((rs, rowNum) -> toDomain(rs))
                .optional();
    }

    private static AgentDefinition toDomain(ResultSet rs) throws SQLException {
        return new AgentDefinition(
                new AgentId(rs.getObject("agent_id", UUID.class)),
                rs.getString("name"),
                rs.getString("model"),
                rs.getString("system_prompt"),
                tools(rs.getArray("allowed_tools")),
                rs.getInt("max_steps"),
                rs.getInt("max_output_tokens"),
                rs.getLong("reserved_tokens"));
    }

    private static List<String> tools(Array array) throws SQLException {
        try {
            return List.of((String[]) array.getArray());
        } finally {
            array.free();
        }
    }
}
