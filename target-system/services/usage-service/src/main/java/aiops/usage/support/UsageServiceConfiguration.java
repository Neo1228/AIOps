package aiops.usage.support;

import aiops.usage.quota.application.TokenQuotaService;
import aiops.usage.quota.domain.TokenQuotaRepository;
import aiops.usage.reservation.application.ModelUsageService;
import aiops.usage.reservation.application.QuotaReservationService;
import aiops.usage.reservation.domain.ProcessedEventRepository;
import aiops.usage.reservation.domain.QuotaReservationRepository;
import java.time.Clock;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.transaction.support.TransactionOperations;

/** 유스케이스 조립: 저장소 포트 구현(JDBC), 트랜잭션, 시계, 설정값 주입. */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(UsageServiceProperties.class)
public class UsageServiceConfiguration {

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    QuotaReservationService quotaReservationService(
            QuotaReservationRepository reservations,
            TokenQuotaRepository tokenQuotas,
            TransactionOperations transactionOperations,
            Clock clock,
            UsageServiceProperties properties) {
        return new QuotaReservationService(
                reservations, tokenQuotas, transactionOperations, clock, properties.reservationTtl());
    }

    @Bean
    ModelUsageService modelUsageService(
            ProcessedEventRepository processedEvents,
            QuotaReservationRepository reservations,
            TokenQuotaRepository tokenQuotas,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new ModelUsageService(processedEvents, reservations, tokenQuotas, transactionOperations, clock);
    }

    @Bean
    TokenQuotaService tokenQuotaService(TokenQuotaRepository tokenQuotas) {
        return new TokenQuotaService(tokenQuotas);
    }
}
