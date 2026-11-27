package aiops.usage.reservation.application;

import aiops.usage.quota.domain.QuotaExceededException;
import aiops.usage.quota.domain.TokenCount;
import aiops.usage.quota.domain.TokenQuotaRepository;
import aiops.usage.quota.domain.WorkspaceNotFoundException;
import aiops.usage.reservation.domain.IdempotencyKeyReusedException;
import aiops.usage.reservation.domain.QuotaReservation;
import aiops.usage.reservation.domain.QuotaReservationNotFoundException;
import aiops.usage.reservation.domain.QuotaReservationRepository;
import aiops.usage.reservation.domain.QuotaReservationStatus;
import aiops.usage.reservation.domain.ReservationId;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Objects;
import java.util.Optional;
import java.util.function.BiConsumer;
import org.springframework.transaction.support.TransactionOperations;

/**
 * 쿼터 예약·확정·해제 유스케이스. 트랜잭션 경계와 멱등 처리 담당 (ADR-0004).
 *
 * <p>트랜잭션 안 원격 호출 없음. 저장 시각은 DB 정밀도(마이크로초)로 절삭.
 */
public class QuotaReservationService {

    static final String RESERVE_QUOTA = "reserveQuota";
    static final String CAPTURE_RESERVATION = "captureReservation";
    static final String RELEASE_RESERVATION = "releaseReservation";

    /** 동시성 충돌(같은 멱등 키 동시 생성, 같은 예약 동시 전이) 시 재판정 최대 횟수. */
    private static final int MAX_ATTEMPTS = 3;

    private final QuotaReservationRepository reservations;
    private final TokenQuotaRepository tokenQuotas;
    private final TransactionOperations transactions;
    private final Clock clock;
    private final Duration reservationTtl;

    public QuotaReservationService(
            QuotaReservationRepository reservations,
            TokenQuotaRepository tokenQuotas,
            TransactionOperations transactions,
            Clock clock,
            Duration reservationTtl) {
        this.reservations = Objects.requireNonNull(reservations, "reservations must not be null");
        this.tokenQuotas = Objects.requireNonNull(tokenQuotas, "tokenQuotas must not be null");
        this.transactions = Objects.requireNonNull(transactions, "transactions must not be null");
        this.clock = Objects.requireNonNull(clock, "clock must not be null");
        this.reservationTtl = Objects.requireNonNull(reservationTtl, "reservationTtl must not be null");
    }

    /**
     * 쿼터 예약. 같은 멱등 키·같은 본문 재요청은 기존 예약 반환.
     *
     * <p>순서: 멱등 키 조회 → 워크스페이스 확인 → 예약 INSERT(이력 포함) → 쿼터 행 원자 갱신(마지막). 쿼터 부족 시 예외로 롤백.
     *
     * @return 생성 또는 기존 예약 식별자
     * @throws WorkspaceNotFoundException 쿼터 미등록 워크스페이스
     * @throws QuotaExceededException 잔여 토큰 부족
     * @throws IdempotencyKeyReusedException 같은 멱등 키, 다른 본문
     */
    public ReservationId reserveQuota(ReserveQuotaCommand command) {
        Objects.requireNonNull(command, "command must not be null");
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            Optional<ReservationId> reserved = transactions.execute(status -> tryReserve(command));
            if (reserved != null && reserved.isPresent()) {
                return reserved.get();
            }
        }
        throw new IllegalStateException(
                "reservation for idempotency key not settled after " + MAX_ATTEMPTS + " attempts");
    }

    /** 예약 확정: 실제 사용량 기록, 남은 예약 토큰 반환. CAPTURED 재요청은 변경 없이 성공. */
    public void captureReservation(ReservationId id, TokenCount actualTokens) {
        Objects.requireNonNull(actualTokens, "actualTokens must not be null");
        transition(
                id,
                QuotaReservationStatus.CAPTURED,
                CAPTURE_RESERVATION,
                (reservation, now) -> reservation.capture(actualTokens, now));
    }

    /** 예약 해제(보상): 예약 토큰 전량 반환. RELEASED 재요청은 변경 없이 성공. */
    public void releaseReservation(ReservationId id) {
        transition(id, QuotaReservationStatus.RELEASED, RELEASE_RESERVATION, QuotaReservation::release);
    }

    /** 예약 조회. 부재 시 {@link QuotaReservationNotFoundException}. */
    public QuotaReservation getReservation(ReservationId id) {
        return reservations.findById(id).orElseThrow(() -> new QuotaReservationNotFoundException(id));
    }

    private Optional<ReservationId> tryReserve(ReserveQuotaCommand command) {
        Optional<QuotaReservation> existing = reservations.findByIdempotencyKey(command.idempotencyKey());
        if (existing.isPresent()) {
            return Optional.of(replay(existing.get(), command));
        }
        if (tokenQuotas.findByWorkspaceId(command.workspaceId()).isEmpty()) {
            throw new WorkspaceNotFoundException(command.workspaceId());
        }
        Instant now = now();
        QuotaReservation reservation = QuotaReservation.reserve(
                ReservationId.newId(),
                command.workspaceId(),
                command.runId(),
                command.idempotencyKey(),
                command.requestedTokens(),
                now,
                reservationTtl);
        if (!reservations.add(reservation, RESERVE_QUOTA)) {
            // 같은 키의 동시 요청이 먼저 커밋: 쓰기 없음, 재조회로 판정
            return Optional.empty();
        }
        if (!tokenQuotas.reserveTokens(command.workspaceId(), command.requestedTokens(), now)) {
            throw new QuotaExceededException(command.workspaceId(), command.requestedTokens());
        }
        return Optional.of(reservation.id());
    }

    private static ReservationId replay(QuotaReservation existing, ReserveQuotaCommand command) {
        if (!existing.matchesRequest(command.workspaceId(), command.runId(), command.requestedTokens())) {
            throw new IdempotencyKeyReusedException(command.idempotencyKey());
        }
        return existing.id();
    }

    private void transition(
            ReservationId id,
            QuotaReservationStatus target,
            String reason,
            BiConsumer<QuotaReservation, Instant> domainTransition) {
        Objects.requireNonNull(id, "id must not be null");
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            Boolean applied = transactions.execute(status -> tryTransition(id, target, reason, domainTransition));
            if (Boolean.TRUE.equals(applied)) {
                return;
            }
        }
        throw new IllegalStateException(
                "reservation " + id + " transition not settled after " + MAX_ATTEMPTS + " attempts");
    }

    private boolean tryTransition(
            ReservationId id,
            QuotaReservationStatus target,
            String reason,
            BiConsumer<QuotaReservation, Instant> domainTransition) {
        QuotaReservation reservation = getReservation(id);
        if (reservation.status() == target) {
            return true; // 같은 종료 상태 재요청: 멱등 성공 (계약 usage-service.openapi.yaml)
        }
        QuotaReservationStatus from = reservation.status();
        Instant now = now();
        domainTransition.accept(reservation, now); // 다른 종료 상태면 IllegalStatusTransitionException
        if (!reservations.update(reservation, from, reason)) {
            return false; // 동시 전이 충돌: 쓰기 없음, 재조회로 판정
        }
        if (target == QuotaReservationStatus.CAPTURED) {
            tokenQuotas.captureTokens(
                    reservation.workspaceId(), reservation.reservedTokens(), reservation.usedTokens(), now);
        } else {
            tokenQuotas.releaseTokens(reservation.workspaceId(), reservation.reservedTokens(), now);
        }
        return true;
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.MICROS);
    }
}
