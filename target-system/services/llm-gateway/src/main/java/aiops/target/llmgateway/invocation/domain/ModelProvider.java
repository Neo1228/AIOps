package aiops.target.llmgateway.invocation.domain;

import java.util.Optional;

/**
 * 포트: LLM 제공자 호출 (프로세스 경계 밖 의존). 명시적 connect/read timeout, Phase 0 재시도 없음 (중복 과금 방지).
 *
 * <p>실패 표현: 별칭 부재 {@link ModelNotFoundException}, 그 밖의 실패 {@link ModelProviderFailedException}.
 */
public interface ModelProvider {

    ModelCompletion complete(ModelPrompt prompt, Optional<Traceparent> traceparent);
}
