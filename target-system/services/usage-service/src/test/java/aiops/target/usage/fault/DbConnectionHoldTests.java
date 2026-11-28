package aiops.target.usage.fault;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.jdbc.CannotGetJdbcConnectionException;

class DbConnectionHoldTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final int POOL_SIZE = 10;

    /** 풀 현재 최대 크기 (실행 중 변경 모사). */
    final AtomicInteger poolSize = new AtomicInteger(POOL_SIZE);

    RecordingDataSource dataSource;
    RecordingExpiryScheduler scheduler;
    DbConnectionHold hold;

    @BeforeEach
    void setUp() {
        dataSource = new RecordingDataSource();
        scheduler = new RecordingExpiryScheduler();
        hold = new DbConnectionHold(dataSource, poolSize::get, Clock.fixed(NOW, ZoneOffset.UTC), scheduler);
    }

    @Test
    void holdsRequestedConnectionsAndSchedulesReleaseAtTtl() {
        HeldConnections held = hold.holdConnections(4, Duration.ofSeconds(90));

        assertThat(held).isEqualTo(new HeldConnections(4, NOW, NOW.plusSeconds(90)));
        assertThat(dataSource.openConnections()).isEqualTo(4);
        assertThat(hold.findHeldConnections()).contains(held);
        assertThat(scheduler.scheduled()).hasSize(1);
        assertThat(scheduler.last().delay()).isEqualTo(Duration.ofSeconds(90));
    }

    @Test
    void returnsConnectionsWhenTtlExpires() {
        hold.holdConnections(POOL_SIZE, Duration.ofSeconds(30));

        scheduler.last().fire();

        assertThat(dataSource.openConnections()).isZero();
        assertThat(hold.findHeldConnections()).isEmpty();
    }

    @Test
    void releaseReturnsConnectionsAndCancelsExpiry() {
        hold.holdConnections(3, Duration.ofSeconds(30));

        hold.releaseConnections();

        assertThat(dataSource.openConnections()).isZero();
        assertThat(hold.findHeldConnections()).isEmpty();
        assertThat(scheduler.last().cancelled()).isTrue();
    }

    @Test
    void releaseWithoutHoldChangesNothing() {
        hold.releaseConnections();

        assertThat(hold.findHeldConnections()).isEmpty();
        assertThat(dataSource.acquiredConnections()).isZero();
    }

    @Test
    void newHoldReturnsPreviousConnectionsFirst() {
        hold.holdConnections(POOL_SIZE, Duration.ofSeconds(30));
        dataSource.limitAvailableConnections(POOL_SIZE);

        HeldConnections replaced = hold.holdConnections(POOL_SIZE, Duration.ofSeconds(60));

        assertThat(dataSource.openConnections()).isEqualTo(POOL_SIZE);
        assertThat(dataSource.acquiredConnections()).isEqualTo(2 * POOL_SIZE);
        assertThat(scheduler.scheduled().getFirst().cancelled()).isTrue();
        assertThat(hold.findHeldConnections()).contains(replaced);
    }

    @Test
    void staleExpiryOfReplacedHoldKeepsCurrentHold() {
        hold.holdConnections(2, Duration.ofSeconds(30));
        HeldConnections current = hold.holdConnections(5, Duration.ofSeconds(60));

        scheduler.scheduled().getFirst().fire();

        assertThat(hold.findHeldConnections()).contains(current);
        assertThat(dataSource.openConnections()).isEqualTo(5);
    }

    @Test
    void staleExpiryAfterReleaseKeepsLaterHold() {
        hold.holdConnections(2, Duration.ofSeconds(30));
        hold.releaseConnections();
        HeldConnections later = hold.holdConnections(2, Duration.ofSeconds(30));

        scheduler.scheduled().getFirst().fire();

        assertThat(hold.findHeldConnections()).contains(later);
        assertThat(dataSource.openConnections()).isEqualTo(2);
    }

    @Test
    void closeReturnsHeldConnections() {
        hold.holdConnections(POOL_SIZE, Duration.ofSeconds(1_800));

        hold.close();

        assertThat(dataSource.openConnections()).isZero();
        assertThat(hold.findHeldConnections()).isEmpty();
        assertThat(scheduler.last().cancelled()).isTrue();
    }

    @Test
    void failedAcquisitionReturnsPartialConnectionsAndLeavesNoHold() {
        dataSource.limitAvailableConnections(3);

        assertThatThrownBy(() -> hold.holdConnections(5, Duration.ofSeconds(30)))
                .isInstanceOf(CannotGetJdbcConnectionException.class)
                .hasMessageContaining("acquired 3 of 5");

        assertThat(dataSource.openConnections()).isZero();
        assertThat(hold.findHeldConnections()).isEmpty();
        assertThat(scheduler.scheduled()).isEmpty();
    }

    @ParameterizedTest
    @ValueSource(ints = {0, -1, POOL_SIZE + 1})
    void rejectsConnectionCountOutsidePoolSize(int count) {
        assertThatThrownBy(() -> hold.holdConnections(count, Duration.ofSeconds(30)))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("1.." + POOL_SIZE);

        assertThat(dataSource.acquiredConnections()).isZero();
    }

    @ParameterizedTest
    @ValueSource(longs = {0, 999, 1_800_001, -1_000})
    void rejectsTtlOutsideRange(long ttlMillis) {
        assertThatThrownBy(() -> hold.holdConnections(1, Duration.ofMillis(ttlMillis)))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessageContaining("ttl");

        assertThat(dataSource.acquiredConnections()).isZero();
    }

    @Test
    void validatesConnectionCountAgainstCurrentPoolSize() {
        poolSize.set(POOL_SIZE + 6);

        HeldConnections held = hold.holdConnections(POOL_SIZE + 6, Duration.ofSeconds(30));

        assertThat(held.count()).isEqualTo(POOL_SIZE + 6);
        assertThat(hold.maxConnections()).isEqualTo(POOL_SIZE + 6);

        hold.releaseConnections();
        poolSize.set(2);

        assertThatThrownBy(() -> hold.holdConnections(3, Duration.ofSeconds(30)))
                .isInstanceOf(IllegalArgumentException.class)
                .hasMessage("connections must be within 1..2");
        assertThat(dataSource.openConnections()).isZero();
    }

    @Test
    void acceptsTtlBoundaries() {
        hold.holdConnections(1, Duration.ofSeconds(1));
        hold.holdConnections(1, DbConnectionHold.MAX_TTL);

        assertThat(scheduler.scheduled())
                .extracting(RecordingExpiryScheduler.Scheduled::delay)
                .containsExactly(Duration.ofSeconds(1), DbConnectionHold.MAX_TTL);
    }

    @Test
    void remainingTimeCountsDownToZero() {
        HeldConnections held = new HeldConnections(1, NOW, NOW.plusSeconds(30));

        assertThat(held.remainingAt(NOW)).isEqualTo(Duration.ofSeconds(30));
        assertThat(held.remainingAt(NOW.plusSeconds(25))).isEqualTo(Duration.ofSeconds(5));
        assertThat(held.remainingAt(NOW.plusSeconds(31))).isZero();
    }
}
