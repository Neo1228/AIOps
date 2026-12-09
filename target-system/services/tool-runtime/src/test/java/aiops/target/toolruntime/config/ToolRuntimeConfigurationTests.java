package aiops.target.toolruntime.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.groups.Tuple.tuple;

import aiops.target.toolruntime.tool.domain.ToolDefinition;
import aiops.target.toolruntime.tool.domain.ToolRegistry;
import java.time.Duration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;

/** application.yml 설정의 조립 결과: 허용 목록 = 실제 툴 4종, 툴별 timeout 바인딩(밑줄 이름 포함). */
@SpringBootTest(webEnvironment = WebEnvironment.NONE)
class ToolRuntimeConfigurationTests {

    @Autowired
    ToolRegistry registry;

    @Test
    void registersRealToolsWithConfiguredTimeouts() {
        assertThat(registry.listTools())
                .extracting(definition -> definition.name().value(), ToolDefinition::timeout)
                .containsExactly(
                        tuple("automation_kpi", Duration.ofSeconds(3)),
                        tuple("calculator", Duration.ofSeconds(1)),
                        tuple("capture_evidence", Duration.ofSeconds(60)),
                        tuple("current_time", Duration.ofSeconds(1)),
                        tuple("evaluate_expressions", Duration.ofSeconds(1)),
                        tuple("incident_detail", Duration.ofSeconds(3)),
                        tuple("incident_list", Duration.ofSeconds(4)),
                        tuple("infra_metrics", Duration.ofSeconds(3)),
                        tuple("knowledge_search", Duration.ofSeconds(2)),
                        tuple("latest_evidence", Duration.ofSeconds(2)));
    }
}
