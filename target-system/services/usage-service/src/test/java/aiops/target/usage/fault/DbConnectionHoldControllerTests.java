package aiops.target.usage.fault;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.delete;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.content;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;

@WebMvcTest(
        controllers = DbConnectionHoldController.class,
        properties = FaultInjectionConfiguration.ENABLED_PROPERTY + "=true")
@Import(DbConnectionHoldControllerTests.HoldConfiguration.class)
class DbConnectionHoldControllerTests {

    private static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    private static final int POOL_SIZE = 4;
    private static final String PATH = "/admin/faults/db-connection-hold";

    @Autowired
    MockMvc mockMvc;

    @Autowired
    DbConnectionHold hold;

    @Autowired
    RecordingDataSource dataSource;

    @Autowired
    RecordingExpiryScheduler scheduler;

    @AfterEach
    void releaseHold() {
        hold.releaseConnections();
    }

    @Test
    void reportsInactiveWithoutHold() throws Exception {
        mockMvc.perform(get(PATH))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.active").value(false))
                .andExpect(jsonPath("$.connections").value(0))
                .andExpect(jsonPath("$.max_connections").value(POOL_SIZE))
                .andExpect(jsonPath("$.remaining_seconds").value(0.0))
                .andExpect(jsonPath("$.expires_at").doesNotExist());
    }

    @Test
    void putHoldsConnectionsWithTtl() throws Exception {
        mockMvc.perform(put(PATH).contentType(MediaType.APPLICATION_JSON).content("""
                        {"connections": 4, "ttl_seconds": 120}"""))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.active").value(true))
                .andExpect(jsonPath("$.connections").value(4))
                .andExpect(jsonPath("$.max_connections").value(POOL_SIZE))
                .andExpect(jsonPath("$.remaining_seconds").value(120.0))
                .andExpect(jsonPath("$.expires_at").value("2026-11-27T10:02:00Z"));

        assertThat(dataSource.openConnections()).isEqualTo(4);
        assertThat(scheduler.last().delay()).isEqualTo(Duration.ofSeconds(120));
        mockMvc.perform(get(PATH)).andExpect(jsonPath("$.active").value(true));
    }

    @Test
    void deleteReturnsConnectionsAndIsIdempotent() throws Exception {
        hold.holdConnections(2, Duration.ofSeconds(60));

        mockMvc.perform(delete(PATH)).andExpect(status().isNoContent());
        mockMvc.perform(delete(PATH)).andExpect(status().isNoContent());

        assertThat(dataSource.openConnections()).isZero();
        mockMvc.perform(get(PATH)).andExpect(jsonPath("$.active").value(false));
    }

    @Test
    void reportsInactiveAfterTtlExpiry() throws Exception {
        hold.holdConnections(2, Duration.ofSeconds(60));

        scheduler.last().fire();

        mockMvc.perform(get(PATH)).andExpect(jsonPath("$.active").value(false));
        assertThat(dataSource.openConnections()).isZero();
    }

    @ParameterizedTest
    @ValueSource(
            strings = {
                "{\"connections\": 1}",
                "{\"ttl_seconds\": 30}",
                "{\"connections\": 0, \"ttl_seconds\": 30}",
                "{\"connections\": 5, \"ttl_seconds\": 30}",
                "{\"connections\": 1, \"ttl_seconds\": 0}",
                "{\"connections\": 1, \"ttl_seconds\": 1801}",
                "{\"connections\": 1, \"ttl_seconds\": 30, \"latency_ms\": 10}",
                "not json"
            })
    void rejectsInvalidRequestWithoutAcquiring(String body) throws Exception {
        int acquiredBefore = dataSource.acquiredConnections();

        mockMvc.perform(put(PATH).contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(status().isBadRequest())
                .andExpect(content().contentType("application/problem+json"))
                .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));

        assertThat(dataSource.acquiredConnections()).isEqualTo(acquiredBefore);
        assertThat(hold.findHeldConnections()).isEmpty();
    }

    @Test
    void acquisitionFailureIsInternalErrorAndLeavesNoHold() throws Exception {
        dataSource.limitAvailableConnections(1);
        try {
            mockMvc.perform(put(PATH).contentType(MediaType.APPLICATION_JSON).content("""
                            {"connections": 2, "ttl_seconds": 30}"""))
                    .andExpect(status().isInternalServerError())
                    .andExpect(jsonPath("$.code").value("INTERNAL_ERROR"));
        } finally {
            dataSource.limitAvailableConnections(Integer.MAX_VALUE);
        }

        assertThat(dataSource.openConnections()).isZero();
        assertThat(hold.findHeldConnections()).isEmpty();
    }

    @TestConfiguration(proxyBeanMethods = false)
    static class HoldConfiguration {

        @Bean
        RecordingDataSource recordingDataSource() {
            return new RecordingDataSource();
        }

        @Bean
        RecordingExpiryScheduler recordingExpiryScheduler() {
            return new RecordingExpiryScheduler();
        }

        @Bean
        DbConnectionHold dbConnectionHold(RecordingDataSource dataSource, RecordingExpiryScheduler scheduler) {
            return new DbConnectionHold(dataSource, () -> POOL_SIZE, Clock.fixed(NOW, ZoneOffset.UTC), scheduler);
        }
    }
}
