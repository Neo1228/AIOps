package aiops.target.ssmleak.billing.domain;

import aiops.target.shared.ssm.SsmTimeouts;
import java.time.Duration;

/** 도메인이 공용 SSM 모듈 타입에 의존: 허용 목록 위반 (음성 픽스처). */
public class UsesSsm {

    public Duration timeout() {
        return SsmTimeouts.parse("p", "1s").orElse(Duration.ZERO);
    }
}
