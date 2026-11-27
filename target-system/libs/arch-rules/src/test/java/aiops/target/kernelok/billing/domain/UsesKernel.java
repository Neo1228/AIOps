package aiops.target.kernelok.billing.domain;

import aiops.target.shared.kernel.IdempotencyKey;

/** 도메인이 공용 커널만 의존: 허용 (양성 픽스처). */
public class UsesKernel {

    public IdempotencyKey key() {
        return new IdempotencyKey("k");
    }
}
