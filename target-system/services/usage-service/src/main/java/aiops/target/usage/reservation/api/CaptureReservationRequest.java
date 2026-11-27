package aiops.target.usage.reservation.api;

import com.fasterxml.jackson.annotation.JsonProperty;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotNull;

/** 계약 {@code CaptureReservationRequest}: Agent Run 전체 모델 호출 토큰 합계. */
public record CaptureReservationRequest(
        @JsonProperty("input_tokens") @NotNull @Min(0) Long inputTokens,
        @JsonProperty("output_tokens") @NotNull @Min(0) Long outputTokens) {}
