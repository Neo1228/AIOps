package aiops.target.usage.reservation.domain;

import aiops.target.shared.kernel.IdempotencyKey;
import aiops.target.shared.kernel.IllegalStatusTransitionException;
import aiops.target.usage.quota.domain.TokenCount;
import aiops.target.usage.quota.domain.WorkspaceId;
import java.time.Duration;
import java.time.Instant;
import java.util.Objects;
import java.util.Optional;

/**
 * Agent Run 하나를 위해 확보한 토큰. 상태 전이는 도메인 메서드로만 수행.
 *
 * <p>전이 표: {@link QuotaReservationStatus}. 만료 판정은 조회 시점 계산 대신 정리 작업의 {@link #expire} 호출 (design-conventions
 * §4 규칙 10).
 *
 * <p>사용량 두 값 (ADR-0010): {@code recordedTokens} = {@code ModelUsageRecorded} 이벤트 합계, {@code usedTokens} = 쿼터 반영 사용량
 * = max(확정 보고값, recordedTokens). 확정 보고값은 확정(capture) 요청 값, 해제·만료는 0.
 */
public final class QuotaReservation {

    private static final String ENTITY = "QuotaReservation";

    private final ReservationId id;
    private final WorkspaceId workspaceId;
    private final AgentRunId runId;
    private final IdempotencyKey idempotencyKey;
    private final TokenCount reservedTokens;
    private final Instant expiresAt;
    private final Instant createdAt;
    private final long version;
    private QuotaReservationStatus status;
    private TokenCount usedTokens;
    private TokenCount recordedTokens;
    private Instant closedAt;

    private QuotaReservation(
            ReservationId id,
            WorkspaceId workspaceId,
            AgentRunId runId,
            IdempotencyKey idempotencyKey,
            QuotaReservationStatus status,
            TokenCount reservedTokens,
            TokenCount usedTokens,
            TokenCount recordedTokens,
            Instant expiresAt,
            Instant createdAt,
            Instant closedAt,
            long version) {
        this.id = Objects.requireNonNull(id, "id must not be null");
        this.workspaceId = Objects.requireNonNull(workspaceId, "workspaceId must not be null");
        this.runId = Objects.requireNonNull(runId, "runId must not be null");
        this.idempotencyKey = Objects.requireNonNull(idempotencyKey, "idempotencyKey must not be null");
        this.status = Objects.requireNonNull(status, "status must not be null");
        this.reservedTokens = Objects.requireNonNull(reservedTokens, "reservedTokens must not be null");
        this.usedTokens = Objects.requireNonNull(usedTokens, "usedTokens must not be null");
        this.recordedTokens = Objects.requireNonNull(recordedTokens, "recordedTokens must not be null");
        this.expiresAt = Objects.requireNonNull(expiresAt, "expiresAt must not be null");
        this.createdAt = Objects.requireNonNull(createdAt, "createdAt must not be null");
        this.closedAt = closedAt;
        this.version = version;
        if (reservedTokens.value() < 1) {
            throw new IllegalArgumentException("reservedTokens must be at least 1");
        }
        if (!expiresAt.isAfter(createdAt)) {
            throw new IllegalArgumentException("expiresAt must be after createdAt");
        }
        if (usedTokens.compareTo(recordedTokens) < 0) {
            throw new IllegalArgumentException("usedTokens must not be less than recordedTokens");
        }
        if (status.isTerminal() != (closedAt != null)) {
            throw new IllegalArgumentException("closedAt must be set exactly for terminal status: " + status);
        }
    }

    /** 새 예약 (RESERVED). 만료 시각 = now + ttl. */
    public static QuotaReservation reserve(
            ReservationId id,
            WorkspaceId workspaceId,
            AgentRunId runId,
            IdempotencyKey idempotencyKey,
            TokenCount requestedTokens,
            Instant now,
            Duration ttl) {
        Objects.requireNonNull(ttl, "ttl must not be null");
        if (ttl.isNegative() || ttl.isZero()) {
            throw new IllegalArgumentException("ttl must be positive: " + ttl);
        }
        return new QuotaReservation(
                id,
                workspaceId,
                runId,
                idempotencyKey,
                QuotaReservationStatus.RESERVED,
                requestedTokens,
                TokenCount.ZERO,
                TokenCount.ZERO,
                now.plus(ttl),
                now,
                null,
                0);
    }

    /** 저장된 상태 복원 (저장소 전용). */
    public static QuotaReservation restore(
            ReservationId id,
            WorkspaceId workspaceId,
            AgentRunId runId,
            IdempotencyKey idempotencyKey,
            QuotaReservationStatus status,
            TokenCount reservedTokens,
            TokenCount usedTokens,
            TokenCount recordedTokens,
            Instant expiresAt,
            Instant createdAt,
            Instant closedAt,
            long version) {
        return new QuotaReservation(
                id,
                workspaceId,
                runId,
                idempotencyKey,
                status,
                reservedTokens,
                usedTokens,
                recordedTokens,
                expiresAt,
                createdAt,
                closedAt,
                version);
    }

    /** 확정: 쿼터 반영 사용량 = max(확정 보고값, 이벤트 기록 합계), 남은 예약 토큰 반환. RESERVED에서만 허용. */
    public void capture(TokenCount actualTokens, Instant now) {
        Objects.requireNonNull(actualTokens, "actualTokens must not be null");
        close(QuotaReservationStatus.CAPTURED, now);
        this.usedTokens = max(actualTokens, recordedTokens);
    }

    /**
     * 모델 호출 1건의 이벤트 사용량 기록. 모든 상태에서 허용 (이벤트 지연 도착, 순서 보장 없음).
     *
     * <p>{@code recordedTokens} 가산 후 {@code usedTokens = max(usedTokens, recordedTokens)}. RESERVED는 예약량이 쿼터를 이미
     * 점유하므로 추가 반영 0, 종료 상태는 {@code usedTokens} 증가분을 쿼터 사용량에 직접 반영 (ADR-0010).
     *
     * @return 쿼터 사용량에 추가 반영할 토큰 수
     */
    public TokenCount recordUsage(TokenCount tokens) {
        Objects.requireNonNull(tokens, "tokens must not be null");
        TokenCount previousUsed = usedTokens;
        this.recordedTokens = recordedTokens.plus(tokens);
        this.usedTokens = max(usedTokens, recordedTokens);
        return status == QuotaReservationStatus.RESERVED ? TokenCount.ZERO : usedTokens.minus(previousUsed);
    }

    /** 해제(보상): 예약 토큰 전량 반환. RESERVED에서만 허용. */
    public void release(Instant now) {
        close(QuotaReservationStatus.RELEASED, now);
    }

    /** 만료: 만료 시각 경과 후 정리 작업 전용. RESERVED에서만 허용. */
    public void expire(Instant now) {
        Objects.requireNonNull(now, "now must not be null");
        if (now.isBefore(expiresAt)) {
            throw new IllegalStateException(ENTITY + " " + id + ": not expired until " + expiresAt);
        }
        close(QuotaReservationStatus.EXPIRED, now);
    }

    /** 멱등 재요청 판정: 같은 워크스페이스·Run·요청 토큰 수 여부. */
    public boolean matchesRequest(WorkspaceId workspaceId, AgentRunId runId, TokenCount requestedTokens) {
        return this.workspaceId.equals(workspaceId)
                && this.runId.equals(runId)
                && this.reservedTokens.equals(requestedTokens);
    }

    private void close(QuotaReservationStatus next, Instant now) {
        Objects.requireNonNull(now, "now must not be null");
        if (!status.canTransitionTo(next)) {
            throw new IllegalStatusTransitionException(ENTITY, id.toString(), status, next);
        }
        this.status = next;
        this.closedAt = now;
    }

    private static TokenCount max(TokenCount a, TokenCount b) {
        return a.compareTo(b) >= 0 ? a : b;
    }

    public ReservationId id() {
        return id;
    }

    public WorkspaceId workspaceId() {
        return workspaceId;
    }

    public AgentRunId runId() {
        return runId;
    }

    public IdempotencyKey idempotencyKey() {
        return idempotencyKey;
    }

    public QuotaReservationStatus status() {
        return status;
    }

    public TokenCount reservedTokens() {
        return reservedTokens;
    }

    /** 쿼터 반영 사용량 (입력 + 출력) = max(확정 보고값, 이벤트 기록 합계). RESERVED이면 이벤트 기록 합계. */
    public TokenCount usedTokens() {
        return usedTokens;
    }

    /** {@code ModelUsageRecorded} 이벤트 기록 사용량 합계 (입력 + 출력). */
    public TokenCount recordedTokens() {
        return recordedTokens;
    }

    public Instant expiresAt() {
        return expiresAt;
    }

    public Instant createdAt() {
        return createdAt;
    }

    /** 종료 상태 도달 시각. RESERVED이면 빈 값. */
    public Optional<Instant> closedAt() {
        return Optional.ofNullable(closedAt);
    }

    /** 저장 시점 버전. 조건부 갱신의 비교 값. */
    public long version() {
        return version;
    }
}
