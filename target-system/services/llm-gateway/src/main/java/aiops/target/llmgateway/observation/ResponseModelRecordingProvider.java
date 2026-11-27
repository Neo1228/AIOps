package aiops.target.llmgateway.observation;

import aiops.target.llmgateway.invocation.domain.ModelCompletion;
import aiops.target.llmgateway.invocation.domain.ModelPrompt;
import aiops.target.llmgateway.invocation.domain.ModelProvider;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.trace.Span;
import java.util.Objects;
import java.util.Optional;

/**
 * 제공자 호출 결과의 모델 이름을 현재 span(HTTP 서버 span {@code POST /v1/model-invocations})에 기록:
 * {@code gen_ai.request.model} = 요청 별칭, {@code gen_ai.response.model} = 제공자 응답 헤더 {@code X-Upstream-Model} 값
 * (naming-reference §2.2). 호출 동작 동일.
 */
public final class ResponseModelRecordingProvider implements ModelProvider {

    static final AttributeKey<String> REQUEST_MODEL = AttributeKey.stringKey("gen_ai.request.model");
    static final AttributeKey<String> RESPONSE_MODEL = AttributeKey.stringKey("gen_ai.response.model");

    private final ModelProvider delegate;

    public ResponseModelRecordingProvider(ModelProvider delegate) {
        this.delegate = Objects.requireNonNull(delegate, "delegate must not be null");
    }

    @Override
    public ModelCompletion complete(ModelPrompt prompt, Optional<Traceparent> traceparent) {
        Span span = Span.current();
        span.setAttribute(REQUEST_MODEL, prompt.model().value());
        ModelCompletion completion = delegate.complete(prompt, traceparent);
        span.setAttribute(RESPONSE_MODEL, completion.responseModel());
        return completion;
    }
}
