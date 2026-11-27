package aiops.target.orchestrator.config;

import aiops.target.shared.ssm.SsmParameterStore;
import aiops.target.shared.ssm.SsmTimeouts;
import java.time.Duration;
import java.util.Optional;

/**
 * agent-orchestrator 시간 설정의 SSM 조회 어댑터: 파라미터 경로 접두사를 붙여 공용 해석({@link SsmTimeouts})에 넘긴다.
 * 시작 시 1회 조회, 값 변경 반영은 재시작 필요 (ADR-0008).
 */
final class ParameterStoreTimeouts {

    static final String PREFIX = "/aiops/target/agent-orchestrator/";

    private final Optional<SsmParameterStore> parameterStore;

    ParameterStoreTimeouts(Optional<SsmParameterStore> parameterStore) {
        this.parameterStore = parameterStore;
    }

    /**
     * @param key 파라미터 이름의 마지막 부분 (예: {@code llm-gateway-read-timeout})
     * @param fallback 설정 대체값
     */
    Duration resolve(String key, Duration fallback) {
        String name = PREFIX + key;
        return SsmTimeouts.resolve(name, fallback, parameterStore.flatMap(store -> store.findValue(name)));
    }
}
