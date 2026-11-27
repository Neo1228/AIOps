package aiops.target.usage.quota.api;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.usage.config.InMemoryApplicationConfiguration;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(TokenQuotaController.class)
@Import(InMemoryApplicationConfiguration.class)
class TokenQuotaControllerTests {

    @Autowired
    MockMvc mockMvc;

    @Autowired
    InMemoryTokenQuotaRepository tokenQuotas;

    @Test
    void returnsQuotaWithRemainingTokens() throws Exception {
        WorkspaceId workspace = new WorkspaceId(UUID.randomUUID());
        tokenQuotas.put(new TokenQuota(
                workspace,
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(1_000),
                TokenCount.of(300),
                TokenCount.of(200)));

        mockMvc.perform(get("/v1/workspaces/{id}/quota", workspace.value()))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.workspace_id").value(workspace.toString()))
                .andExpect(jsonPath("$.period_start").value("2026-01-01T00:00:00Z"))
                .andExpect(jsonPath("$.period_end").value("2027-01-01T00:00:00Z"))
                .andExpect(jsonPath("$.limit_tokens").value(1000))
                .andExpect(jsonPath("$.used_tokens").value(300))
                .andExpect(jsonPath("$.reserved_tokens").value(200))
                .andExpect(jsonPath("$.remaining_tokens").value(500));
    }

    @Test
    void unknownWorkspaceIsNotFound() throws Exception {
        mockMvc.perform(get("/v1/workspaces/{id}/quota", UUID.randomUUID()))
                .andExpect(status().isNotFound())
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.code").value("WORKSPACE_NOT_FOUND"))
                .andExpect(jsonPath("$.category").value("POLICY_REJECTION"));
    }
}
