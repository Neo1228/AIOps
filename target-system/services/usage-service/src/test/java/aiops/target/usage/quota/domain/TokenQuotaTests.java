package aiops.target.usage.quota.domain;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import aiops.target.shared.kernel.TokenCount;
import aiops.target.shared.kernel.WorkspaceId;
import java.time.Instant;
import java.util.UUID;
import org.junit.jupiter.api.Test;

class TokenQuotaTests {

    private static final WorkspaceId WORKSPACE = new WorkspaceId(UUID.randomUUID());
    private static final Instant START = Instant.parse("2026-01-01T00:00:00Z");
    private static final Instant END = Instant.parse("2027-01-01T00:00:00Z");

    private static TokenQuota quota(long limit, long used, long reserved) {
        return new TokenQuota(
                WORKSPACE, START, END, TokenCount.of(limit), TokenCount.of(used), TokenCount.of(reserved));
    }

    @Test
    void remainingTokensSubtractsUsedAndReserved() {
        assertThat(quota(100, 30, 20).remainingTokens()).isEqualTo(TokenCount.of(50));
    }

    @Test
    void remainingTokensNeverGoesBelowZeroWhenUsageExceedsLimit() {
        assertThat(quota(100, 120, 0).remainingTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void reserveAddsToReservedWhenRemainingIsExactlyEnough() {
        TokenQuota reserved = quota(100, 30, 20).reserve(TokenCount.of(50));

        assertThat(reserved.reservedTokens()).isEqualTo(TokenCount.of(70));
        assertThat(reserved.remainingTokens()).isEqualTo(TokenCount.ZERO);
    }

    @Test
    void rejectsReservationWhenQuotaIsExhausted() {
        TokenQuota quota = quota(100, 30, 20);

        assertThatThrownBy(() -> quota.reserve(TokenCount.of(51)))
                .isInstanceOf(QuotaExceededException.class)
                .satisfies(e ->
                        assertThat(((QuotaExceededException) e).workspaceId()).isEqualTo(WORKSPACE));
    }

    @Test
    void captureMovesReservedTokensToActualUsage() {
        TokenQuota captured = quota(100, 0, 40).capture(TokenCount.of(40), TokenCount.of(25));

        assertThat(captured.reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(captured.usedTokens()).isEqualTo(TokenCount.of(25));
        assertThat(captured.remainingTokens()).isEqualTo(TokenCount.of(75));
    }

    @Test
    void captureRecordsUsageAboveReservation() {
        TokenQuota captured = quota(100, 0, 40).capture(TokenCount.of(40), TokenCount.of(60));

        assertThat(captured.usedTokens()).isEqualTo(TokenCount.of(60));
    }

    @Test
    void releaseReturnsAllReservedTokens() {
        TokenQuota released = quota(100, 10, 40).release(TokenCount.of(40));

        assertThat(released.reservedTokens()).isEqualTo(TokenCount.ZERO);
        assertThat(released.usedTokens()).isEqualTo(TokenCount.of(10));
    }

    @Test
    void rejectsPeriodEndNotAfterStart() {
        assertThatThrownBy(() ->
                        new TokenQuota(WORKSPACE, START, START, TokenCount.of(1), TokenCount.ZERO, TokenCount.ZERO))
                .isInstanceOf(IllegalArgumentException.class);
    }

    @Test
    void addUsageIncreasesUsedTokensBeyondLimitWithoutTouchingReserved() {
        TokenQuota updated = quota(100, 90, 10).addUsage(TokenCount.of(25));

        assertThat(updated.usedTokens()).isEqualTo(TokenCount.of(115));
        assertThat(updated.reservedTokens()).isEqualTo(TokenCount.of(10));
        assertThat(updated.remainingTokens()).isEqualTo(TokenCount.ZERO);
    }
}
