package aiops.target.billingsvc.billing.domain;

import aiops.target.billingsvc.quota.domain.Quota;

/** 같은 서비스의 다른 기능 domain에 의존: 허용 (양성 픽스처). */
public class Statement {

    private final Quota quota;

    public Statement(Quota quota) {
        this.quota = quota;
    }
}
