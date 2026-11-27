package aiops.target.usage.config;

import aiops.target.usage.fixture.InMemoryTransactions;
import aiops.target.usage.quota.application.TokenQuotaService;
import aiops.target.usage.quota.infrastructure.InMemoryTokenQuotaRepository;
import aiops.target.usage.reservation.application.QuotaReservationService;
import aiops.target.usage.reservation.infrastructure.InMemoryQuotaReservationRepository;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;

/** API slice 테스트용 유스케이스 조립: 메모리 저장소, 고정 시계. */
@TestConfiguration(proxyBeanMethods = false)
public class InMemoryApplicationConfiguration {

    public static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    public static final Duration RESERVATION_TTL = Duration.ofMinutes(5);

    @Bean
    InMemoryTokenQuotaRepository inMemoryTokenQuotaRepository() {
        return new InMemoryTokenQuotaRepository();
    }

    @Bean
    InMemoryQuotaReservationRepository inMemoryQuotaReservationRepository() {
        return new InMemoryQuotaReservationRepository();
    }

    @Bean
    QuotaReservationService quotaReservationService(
            InMemoryQuotaReservationRepository reservations, InMemoryTokenQuotaRepository tokenQuotas) {
        return new QuotaReservationService(
                reservations,
                tokenQuotas,
                new InMemoryTransactions(reservations, tokenQuotas),
                Clock.fixed(NOW, ZoneOffset.UTC),
                RESERVATION_TTL);
    }

    @Bean
    TokenQuotaService tokenQuotaService(InMemoryTokenQuotaRepository tokenQuotas) {
        return new TokenQuotaService(tokenQuotas);
    }
}
