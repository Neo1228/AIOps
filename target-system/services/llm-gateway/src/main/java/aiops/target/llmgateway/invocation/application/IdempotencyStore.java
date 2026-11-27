package aiops.target.llmgateway.invocation.application;

import aiops.target.llmgateway.invocation.domain.IdempotencyKey;
import aiops.target.llmgateway.invocation.domain.ModelInvocation;
import java.util.function.Supplier;

/**
 * 멱등 키별 요청 본문과 결과의 저장 포트 (ADR-0006). 같은 키·같은 본문 → 저장 결과, 같은 키·다른 본문 → 거절, 첫 요청 처리 중 → 거절.
 */
public interface IdempotencyStore {

    /** 키의 첫 요청이면 action 실행 후 결과 저장, 재요청이면 저장 결과 반환. action 예외 시 키 해제 후 전파. */
    ModelInvocation execute(IdempotencyKey key, InvokeModelCommand command, Supplier<ModelInvocation> action);

    /** 현재 저장 수. */
    int size();
}
