package aiops.target.llmgateway.invocation.domain;

import java.io.Serial;

/** 제공자에 등록되지 않은 모델 별칭. 정책 거절(MODEL_NOT_FOUND). */
public final class ModelNotFoundException extends RuntimeException {

    @Serial
    private static final long serialVersionUID = 1L;

    private final transient ModelAlias model;

    public ModelNotFoundException(ModelAlias model) {
        super("model not found: " + model);
        this.model = model;
    }

    public ModelAlias model() {
        return model;
    }
}
