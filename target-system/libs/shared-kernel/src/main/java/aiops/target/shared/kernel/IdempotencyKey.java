package aiops.target.shared.kernel;

import java.util.Objects;

/** 생성 요청의 멱등 키 (Idempotency-Key 헤더 값). 1~128자, 공백만으로 구성 불가. 서비스 공통 헤더 계약 (design-conventions §5). */
public record IdempotencyKey(String value) {

    public static final int MAX_LENGTH = 128;

    public IdempotencyKey {
        Objects.requireNonNull(value, "value must not be null");
        if (value.isBlank() || value.length() > MAX_LENGTH) {
            throw new IllegalArgumentException("idempotency key must be 1.." + MAX_LENGTH + " non-blank chars");
        }
    }

    @Override
    public String toString() {
        return value;
    }
}
