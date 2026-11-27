package aiops.target.llmgateway.invocation.domain;

import java.util.Objects;

/** 모델 별칭: 클라이언트 노출 모델 이름 (예: {@code aiops-chat-small}). 1~128자, 공백만으로 구성 불가. */
public record ModelAlias(String value) {

    public static final int MAX_LENGTH = 128;

    public ModelAlias {
        Objects.requireNonNull(value, "value must not be null");
        if (value.isBlank() || value.length() > MAX_LENGTH) {
            throw new IllegalArgumentException("model alias must be 1.." + MAX_LENGTH + " non-blank chars");
        }
    }

    @Override
    public String toString() {
        return value;
    }
}
