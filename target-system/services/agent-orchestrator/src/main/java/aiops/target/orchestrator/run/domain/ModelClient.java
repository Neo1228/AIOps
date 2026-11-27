package aiops.target.orchestrator.run.domain;

import java.time.Duration;

/**
 * llm-gateway 모델 호출 포트. 재시도 없음 (Phase 0 모델 호출 재시도 금지, 중복 과금 방지).
 *
 * <p>실패: {@link DownstreamFailedException}, {@link DownstreamRejectedException}.
 */
public interface ModelClient {

    /** 모델 호출 ({@code invokeModel}). 멱등 키: 스텝 ID. */
    ModelCompletion invokeModel(
            ModelPrompt prompt, String idempotencyKey, PropagationContext context, Duration timeout);
}
