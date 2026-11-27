package aiops.target.usage.quota.application;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import aiops.target.usage.quota.domain.WorkspaceNotFoundException;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class TokenQuotaServiceTests {

    private final InMemoryTokenQuotaRepository tokenQuotas = new InMemoryTokenQuotaRepository();
    private final TokenQuotaService service = new TokenQuotaService(tokenQuotas);

    @Test
    void returnsQuotaOfRegisteredWorkspace() {
        TokenQuota quota = new TokenQuota(
                new WorkspaceId(UUID.randomUUID()),
                Instant.parse("2026-01-01T00:00:00Z"),
                Instant.parse("2027-01-01T00:00:00Z"),
                TokenCount.of(10),
                TokenCount.of(1),
                TokenCount.of(2));
        tokenQuotas.put(quota);

        assertThat(service.getTokenQuota(quota.workspaceId())).isEqualTo(quota);
    }

    @Test
    void unknownWorkspaceIsNotFound() {
        assertThatThrownBy(() -> service.getTokenQuota(new WorkspaceId(UUID.randomUUID())))
                .isInstanceOf(WorkspaceNotFoundException.class);
    }
}
