package dev.iip.aip.usage.reservation.domain;

import java.util.Objects;

/**
 * 0 이상의 토큰 개수.
 *
 * <p>같은 타입의 다른 의미(예상·실사용)는 필드 이름으로 구분: {@code estimatedTokens}, {@code consumedTokens}.
 */
public record TokenCount(long value) implements Comparable<TokenCount> {

    public static final TokenCount ZERO = new TokenCount(0);

    public TokenCount {
        if (value < 0) {
            throw new IllegalArgumentException("token count must not be negative: " + value);
        }
    }

    public static TokenCount of(long value) {
        return new TokenCount(value);
    }

    /** 합계. long 범위 초과 시 {@link ArithmeticException}. */
    public TokenCount plus(TokenCount other) {
        Objects.requireNonNull(other, "other must not be null");
        return new TokenCount(Math.addExact(value, other.value));
    }

    /** 차감. 결과가 음수면 {@link IllegalArgumentException}. */
    public TokenCount minus(TokenCount other) {
        Objects.requireNonNull(other, "other must not be null");
        if (other.value > value) {
            throw new IllegalArgumentException("token count must not become negative: " + value + " - " + other.value);
        }
        return new TokenCount(value - other.value);
    }

    @Override
    public int compareTo(TokenCount other) {
        return Long.compare(value, other.value);
    }
}
