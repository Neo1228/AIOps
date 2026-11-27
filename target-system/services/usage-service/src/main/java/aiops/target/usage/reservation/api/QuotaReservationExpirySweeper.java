package aiops.target.usage.reservation.api;

import aiops.target.usage.reservation.application.QuotaReservationService;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import java.util.Objects;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * 만료 예약 정리 작업(인바운드 스케줄 어댑터). 만료 시각이 지난 RESERVED 예약을 EXPIRED로 전이, 예약 토큰 반환 (G-01).
 *
 * <p>스케줄 등록은 설정 클래스 담당 (고정 지연). 단일 인스턴스 기준 설계이나 대상 조회가 {@code FOR UPDATE SKIP LOCKED}이므로 다중 인스턴스 동시
 * 실행에도 같은 예약 중복 처리 없음. 실행 1회 = 가득 찬 배치가 나오는 동안 반복, 최대 {@link #MAX_BATCHES_PER_SWEEP}회 (나머지는 다음 주기).
 *
 * <p>실패는 경고 로그만 남기고 전파하지 않음: 스케줄러 지속 실행.
 */
public final class QuotaReservationExpirySweeper {

    private static final Logger log = LoggerFactory.getLogger(QuotaReservationExpirySweeper.class);

    static final String EXPIRED_RESERVATIONS = "aiops.quota.reservations.expired";

    /** 실행 1회 최대 배치 수. 대량 만료 시 한 실행의 장기 점유 방지. */
    static final int MAX_BATCHES_PER_SWEEP = 10;

    private final QuotaReservationService reservations;
    private final int batchSize;
    private final Counter expired;

    public QuotaReservationExpirySweeper(
            QuotaReservationService reservations, int batchSize, MeterRegistry meterRegistry) {
        this.reservations = Objects.requireNonNull(reservations, "reservations must not be null");
        if (batchSize < 1) {
            throw new IllegalArgumentException("batchSize must be at least 1");
        }
        this.batchSize = batchSize;
        this.expired = Counter.builder(EXPIRED_RESERVATIONS)
                .description("만료 정리 작업이 EXPIRED로 전이한 쿼터 예약 수")
                .register(Objects.requireNonNull(meterRegistry, "meterRegistry must not be null"));
    }

    /** 정리 실행 1회. 예외 비전파. */
    public void sweep() {
        try {
            for (int batch = 0; batch < MAX_BATCHES_PER_SWEEP; batch++) {
                int count = reservations.expireReservations(batchSize).size();
                expired.increment(count);
                if (count < batchSize) {
                    return;
                }
            }
        } catch (RuntimeException e) {
            log.atWarn()
                    .setMessage("quota reservation expiry failed ({})")
                    .addArgument(e.toString())
                    .addKeyValue("event", "quota_reservation_expiry_failed")
                    .addKeyValue("exception", e.toString())
                    .log();
        }
    }
}
