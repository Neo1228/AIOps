package aiops.target.usage.fault;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;

/**
 * {@code PUT /admin/faults/db-connection-hold} 본문.
 *
 * @param connections 점유 커넥션 수 (1~풀 최대 크기, 상한은 {@link DbConnectionHold} 검사)
 * @param ttlSeconds 자동 반환까지의 초 (필수, 1~1800)
 */
public record HoldDbConnectionsRequest(
        @JsonProperty("connections") @NotNull @Min(1) Integer connections,

        @JsonProperty("ttl_seconds") @NotNull @Min(1) @Max(1_800)
        Integer ttlSeconds) {}
