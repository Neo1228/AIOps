package aiops.target.usage.quota.infrastructure;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.usage.TestWorkspaces;
import aiops.target.usage.UsageDatabaseTest;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuota;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DataIntegrityViolationException;
import org.springframework.jdbc.core.simple.JdbcClient;

@UsageDatabaseTest
class JdbcTokenQuotaRepositoryTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");

    @Autowired
    JdbcTokenQuotaRepository repository;

    @Autowired
    JdbcClient jdbcClient;

    TestWorkspaces workspaces;

    @BeforeEach
    void setUp() {
        workspaces = new TestWorkspaces(jdbcClient);
    }

    @AfterEach
    void tearDown() {
        workspaces.deleteAll();
    }

    @Test
    void findsSeededWorkspaces() {
        WorkspaceId seeded = new WorkspaceId(UUID.fromString("00000000-0000-4000-8000-000000000002"));

        assertThat(repository.findByWorkspaceId(seeded))
                .get()
                .extracting(TokenQuota::limitTokens)
                .isEqualTo(TokenCount.of(1000));
    }

    @Test
    void findReturnsEmptyForUnknownWorkspace() {
        assertThat(repository.findByWorkspaceId(new WorkspaceId(UUID.randomUUID())))
                .isEmpty();
    }

    @Test
    void reserveTokensSucceedsUpToRemainingAndRejectsBeyond() {
        WorkspaceId workspace = workspaces.create(100);

        assertThat(repository.reserveTokens(workspace, TokenCount.of(60), NOW)).isTrue();
        assertThat(repository.reserveTokens(workspace, TokenCount.of(41), NOW)).isFalse();
        assertThat(repository.reserveTokens(workspace, TokenCount.of(40), NOW)).isTrue();

        TokenQuota quota = repository.findByWorkspaceId(workspace).orElseThrow();
        assertThat(quota.reservedTokens()).isEqualTo(TokenCount.of(100));
        assertThat(quota.remainingTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void reserveTokensReturnsFalseForUnknownWorkspace() {
        assertThat(repository.reserveTokens(new WorkspaceId(UUID.randomUUID()), TokenCount.of(1), NOW))
                .isFalse();
    }

    @Test
    void captureAndReleaseMatchDomainArithmetic() {
        WorkspaceId workspace = workspaces.create(100);
        repository.reserveTokens(workspace, TokenCount.of(40), NOW);
        repository.reserveTokens(workspace, TokenCount.of(30), NOW);
        TokenQuota expected = repository
                .findByWorkspaceId(workspace)
                .orElseThrow()
                .capture(TokenCount.of(40), TokenCount.of(25))
                .release(TokenCount.of(30));

        repository.captureTokens(workspace, TokenCount.of(40), TokenCount.of(25), NOW);
        repository.releaseTokens(workspace, TokenCount.of(30), NOW);

        assertThat(repository.findByWorkspaceId(workspace)).contains(expected);
    }

    @Test
    void reservedTokensCannotGoNegative() {
        WorkspaceId workspace = workspaces.create(100);

        assertThatThrownBy(() -> repository.releaseTokens(workspace, TokenCount.of(1), NOW))
                .isInstanceOf(DataIntegrityViolationException.class);
    }

    @Test
    void captureForUnknownWorkspaceFails() {
        assertThatThrownBy(() -> repository.captureTokens(
                        new WorkspaceId(UUID.randomUUID()), TokenCount.of(1), TokenCount.of(1), NOW))
                .isInstanceOf(IllegalStateException.class);
    }

    @Test
    void addUsedTokensMatchesDomainRuleAndAllowsUsageBeyondLimit() {
        WorkspaceId workspace = workspaces.create(100);
        TokenQuota expected =
                repository.findByWorkspaceId(workspace).orElseThrow().addUsage(TokenCount.of(130));

        repository.addUsedTokens(workspace, TokenCount.of(130), NOW);

        assertThat(repository.findByWorkspaceId(workspace)).contains(expected);
        assertThat(expected.remainingTokens()).isEqualTo(TokenCount.ZERO);
    }
}
