package aiops.target.usage.reservation.application;

import aiops.target.shared.web.IdempotencyKeyReusedException;
import aiops.target.shared.web.IdempotencyRequestInProgressException;
import aiops.target.usage.quota.domain.QuotaExceededException;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.TokenQuotaRepository;
import aiops.target.usage.quota.domain.WorkspaceNotFoundException;
import aiops.target.usage.reservation.domain.QuotaReservation;
import aiops.target.usage.reservation.domain.QuotaReservationNotFoundException;
import aiops.target.usage.reservation.domain.QuotaReservationRepository;
import aiops.target.usage.reservation.domain.QuotaReservationStatus;
import aiops.target.usage.reservation.domain.ReservationId;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.Optional;
import java.util.function.BiConsumer;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.slf4j.spi.LoggingEventBuilder;
import org.springframework.transaction.support.TransactionOperations;

/**
 * 쿼터 예약·확정·해제 유스케이스. 트랜잭션 경계와 멱등 처리 담당 (ADR-0004).
 *
 * <p>트랜잭션 안 원격 호출 없음. 저장 시각은 DB 정밀도(마이크로초)로 절삭.
 */
public class QuotaReservationService {

    private static final Logger log = LoggerFactory.getLogger(QuotaReservationService.class);

    static final String RESERVE_QUOTA = "reserveQuota";
    static final String CAPTURE_RESERVATION = "captureReservation";
    static final String RELEASE_RESERVATION = "releaseReservation";
    static final String EXPIRE_RESERVATIONS = "expireReservations";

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
     * @throws IdempotencyRequestInProgressException 같은 멱등 키 동시 요청의 결과가 재판정 횟수 안에 미확정
     */
    public ReservationId reserveQuota(ReserveQuotaCommand command) {
        Objects.requireNonNull(command, "command must not be null");
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            Optional<ReserveOutcome> outcome;
            try {
                outcome = transactions.execute(status -> tryReserve(command));
            } catch (QuotaExceededException e) {
                logEvent(
                        "quota_reservation_rejected",
                        "workspace_id",
                        command.workspaceId(),
                        "requested_tokens",
                        command.requestedTokens().value(),
                        "error_code",
                        "QUOTA_EXCEEDED");
                throw e;
            }
            if (outcome != null && outcome.isPresent()) {
                if (outcome.get().created()) {
                    logEvent(
                            "quota_reservation_created",
                            "reservation_id",
                            outcome.get().id(),
                            "workspace_id",
                            command.workspaceId(),
                            "run_id",
                            command.runId(),
                            "reserved_tokens",
                            command.requestedTokens().value());
                }
                return outcome.get().id();
            }
        }
        throw new IdempotencyRequestInProgressException(command.idempotencyKey(), MAX_ATTEMPTS);
    }

    /**
     * 예약 확정: 쿼터 반영 사용량 = max(확정 보고값, 이벤트 기록 합계), 남은 예약 토큰 반환. CAPTURED 재요청은 변경 없이 성공.
     */
    public void captureReservation(ReservationId id, TokenCount actualTokens) {
        Objects.requireNonNull(actualTokens, "actualTokens must not be null");
        transition(
                id,
                QuotaReservationStatus.CAPTURED,
                CAPTURE_RESERVATION,
                (reservation, now) -> reservation.capture(actualTokens, now));
    }

    /** 예약 해제(보상): 예약 토큰 전량 반환, 이벤트 기록 사용량은 쿼터 사용량에 반영. RELEASED 재요청은 변경 없이 성공. */
    public void releaseReservation(ReservationId id) {
        transition(id, QuotaReservationStatus.RELEASED, RELEASE_RESERVATION, QuotaReservation::release);
    }

    /**
     * 만료 정리: 만료 시각이 지난 RESERVED 예약을 EXPIRED로 전이 (최대 limit건, 한 트랜잭션). 쿼터 처리는 해제와 동일: 예약 토큰 전량 반환, 이벤트
     * 기록 사용량은 쿼터 사용량에 반영 (ADR-0010).
     *
     * <p>대상 조회는 {@code FOR UPDATE SKIP LOCKED}: 다른 인스턴스가 처리 중인 예약은 제외. 조회 후 상태가 바뀐 예약·동시 전이 충돌은 건너뜀.
     *
     * @return 이번 호출에서 EXPIRED로 전이된 예약
     */
    public List<QuotaReservation> expireReservations(int limit) {
        if (limit < 1) {
            throw new IllegalArgumentException("limit must be positive");
        }
        List<QuotaReservation> expired = transactions.execute(status -> tryExpire(limit));
        List<QuotaReservation> result = expired == null ? List.of() : List.copyOf(expired);
        for (QuotaReservation reservation : result) {
            logEvent(
                    "quota_reservation_expired",
                    "reservation_id",
                    reservation.id(),
                    "workspace_id",
                    reservation.workspaceId(),
                    "run_id",
                    reservation.runId(),
                    "reserved_tokens",
                    reservation.reservedTokens().value(),
                    "used_tokens",
                    reservation.usedTokens().value(),
                    "expires_at",
                    reservation.expiresAt());
        }
        return result;
    }

    /** 예약 조회. 부재 시 {@link QuotaReservationNotFoundException}. */
    public QuotaReservation getReservation(ReservationId id) {
        return reservations.findById(id).orElseThrow(() -> new QuotaReservationNotFoundException(id));
    }

    private Optional<ReserveOutcome> tryReserve(ReserveQuotaCommand command) {
        Optional<QuotaReservation> existing = reservations.findByIdempotencyKey(command.idempotencyKey());
        if (existing.isPresent()) {
            return Optional.of(new ReserveOutcome(replay(existing.get(), command), false));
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
        return Optional.of(new ReserveOutcome(reservation.id(), true));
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
            TransitionOutcome outcome =
                    transactions.execute(status -> tryTransition(id, target, reason, domainTransition));
            if (outcome != null && outcome.resolved()) {
                outcome.applied()
                        .ifPresent(reservation -> logEvent(
                                "quota_reservation_" + target.name().toLowerCase(Locale.ROOT),
                                "reservation_id",
                                reservation.id(),
                                "workspace_id",
                                reservation.workspaceId(),
                                "reserved_tokens",
                                reservation.reservedTokens().value(),
                                "used_tokens",
                                reservation.usedTokens().value()));
                return;
            }
        }
        throw new IllegalStateException(
                "reservation " + id + " transition not resolved after " + MAX_ATTEMPTS + " attempts");
    }

    private TransitionOutcome tryTransition(
            ReservationId id,
            QuotaReservationStatus target,
            String reason,
            BiConsumer<QuotaReservation, Instant> domainTransition) {
        QuotaReservation reservation = getReservation(id);
        if (reservation.status() == target) {
            return TransitionOutcome.ALREADY_IN_TARGET; // 같은 종료 상태 재요청: 멱등 성공 (계약 usage-service.openapi.yaml)
        }
        QuotaReservationStatus from = reservation.status();
        Instant now = now();
        domainTransition.accept(reservation, now); // 다른 종료 상태면 IllegalStatusTransitionException
        if (!reservations.update(reservation, from, reason)) {
            return TransitionOutcome.CONFLICT; // 동시 전이 충돌: 쓰기 없음, 재조회로 판정
        }
        if (target == QuotaReservationStatus.CAPTURED) {
            tokenQuotas.captureTokens(
                    reservation.workspaceId(), reservation.reservedTokens(), reservation.usedTokens(), now);
        } else {
            returnReservedTokens(reservation, now);
        }
        return new TransitionOutcome(true, Optional.of(reservation));
    }

    private List<QuotaReservation> tryExpire(int limit) {
        Instant now = now();
        List<QuotaReservation> expired = new ArrayList<>();
        for (ReservationId id : reservations.listExpiredReservationIds(now, limit)) {
            Optional<QuotaReservation> found = reservations.findById(id);
            if (found.isEmpty() || found.get().status() != QuotaReservationStatus.RESERVED) {
                continue; // 조회 후 다른 경로로 종료: 건너뜀
            }
            QuotaReservation reservation = found.get();
            reservation.expire(now);
            if (!reservations.update(reservation, QuotaReservationStatus.RESERVED, EXPIRE_RESERVATIONS)) {
                continue; // 동시 전이 충돌: 다른 경로의 전이 우선, 다음 정리 주기에 재판정
            }
            returnReservedTokens(reservation, now);
            expired.add(reservation);
        }
        return expired;
    }

    /** 해제·만료 공통 쿼터 처리: 예약 토큰 전량 반환, 이벤트 기록 사용량은 쿼터 사용량 반영. */
    private void returnReservedTokens(QuotaReservation reservation, Instant now) {
        tokenQuotas.releaseTokens(reservation.workspaceId(), reservation.reservedTokens(), now);
        if (reservation.usedTokens().value() > 0) {
            // 해제·만료 전 도착한 이벤트 사용량: 이미 소비된 토큰 → 쿼터 사용량 반영 (ADR-0010)
            tokenQuotas.addUsedTokens(reservation.workspaceId(), reservation.usedTokens(), now);
        }
    }

    private Instant now() {
        return clock.instant().truncatedTo(ChronoUnit.MICROS);
    }

    /**
     * 사건 로그 (design-conventions §7.4 {@code event} 키). 키-값은 SLF4J key-value와 메시지 양쪽에 기록: JSON 구조화 출력 전환(P0-11)
     * 전까지 평문 로그에서도 조회 가능.
     */
    private static void logEvent(String event, Object... keyValues) {
        LoggingEventBuilder builder = log.atInfo().addKeyValue("event", event);
        StringBuilder message = new StringBuilder(event);
        for (int i = 0; i + 1 < keyValues.length; i += 2) {
            String key = (String) keyValues[i];
            Object value = keyValues[i + 1];
            builder = builder.addKeyValue(key, value);
            message.append(' ').append(key).append('=').append(value);
        }
        builder.log(message.toString());
    }

    /** 예약 트랜잭션 결과: 새 예약 여부 포함. */
    private record ReserveOutcome(ReservationId id, boolean created) {}

    /** 전이 트랜잭션 결과. resolved = false이면 동시 충돌로 재판정 필요, applied = 이번 호출의 전이 저장 결과. */
    private record TransitionOutcome(boolean resolved, Optional<QuotaReservation> applied) {

        static final TransitionOutcome ALREADY_IN_TARGET = new TransitionOutcome(true, Optional.empty());
        static final TransitionOutcome CONFLICT = new TransitionOutcome(false, Optional.empty());
    }
}
