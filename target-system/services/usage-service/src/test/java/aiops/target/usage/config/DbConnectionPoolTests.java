package aiops.target.usage.config;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import com.zaxxer.hikari.HikariConfig;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;

class DbConnectionPoolTests {

    private final AtomicInteger evictions = new AtomicInteger();

    @Test
    void fixedSizePoolKeepsMinimumIdleEqualToMaximum() {
        HikariConfig config = pool(10, 10);
        DbConnectionPool pool = new DbConnectionPool(config, evictions::incrementAndGet);

        pool.resize(5);
        assertThat(config.getMaximumPoolSize()).isEqualTo(5);
        assertThat(config.getMinimumIdle()).isEqualTo(5);

        pool.resize(20);
        assertThat(config.getMaximumPoolSize()).isEqualTo(20);
        assertThat(config.getMinimumIdle()).isEqualTo(20);
    }

    @Test
    void unsetMinimumIdleIsTreatedAsFixedSizePool() {
        HikariConfig config = new HikariConfig();
        config.setMaximumPoolSize(10);
        DbConnectionPool pool = new DbConnectionPool(config, evictions::incrementAndGet);

        pool.resize(16);

        assertThat(config.getMaximumPoolSize()).isEqualTo(16);
        assertThat(config.getMinimumIdle()).isEqualTo(16);
    }

    @Test
    void configuredMinimumIdleIsCappedByMaximumAndRestoredWhenRaisedAgain() {
        HikariConfig config = pool(10, 4);
        DbConnectionPool pool = new DbConnectionPool(config, evictions::incrementAndGet);

        pool.resize(2);
        assertThat(config.getMaximumPoolSize()).isEqualTo(2);
        assertThat(config.getMinimumIdle()).isEqualTo(2);

        pool.resize(10);
        assertThat(config.getMaximumPoolSize()).isEqualTo(10);
        assertThat(config.getMinimumIdle()).isEqualTo(4);
    }

    @Test
    void shrinkEvictsIdleConnectionsAndGrowthDoesNot() {
        HikariConfig config = pool(10, 10);
        DbConnectionPool pool = new DbConnectionPool(config, evictions::incrementAndGet);

        pool.resize(16);
        assertThat(evictions).hasValue(0);

        pool.resize(6);
        assertThat(evictions).hasValue(1);

        pool.resize(6);
        assertThat(evictions).hasValue(1);
    }

    @Test
    void rejectsMaximumBelowOne() {
        HikariConfig config = pool(10, 10);
        DbConnectionPool pool = new DbConnectionPool(config, evictions::incrementAndGet);

        assertThatThrownBy(() -> pool.resize(0)).isInstanceOf(IllegalArgumentException.class);
        assertThat(config.getMaximumPoolSize()).isEqualTo(10);
        assertThat(evictions).hasValue(0);
    }

    private static HikariConfig pool(int maximumPoolSize, int minimumIdle) {
        HikariConfig config = new HikariConfig();
        config.setMaximumPoolSize(maximumPoolSize);
        config.setMinimumIdle(minimumIdle);
        return config;
    }
}
