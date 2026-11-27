package aiops.target.orchestrator.observation;

import io.opentelemetry.api.common.AttributeKey;

/** OTel GenAI semantic conventions v0.1.0 속성·값 (naming-reference §2). 지표 태그 이름도 같은 문자열 사용. */
final class GenAiAttributes {

    static final AttributeKey<String> OPERATION_NAME = AttributeKey.stringKey("gen_ai.operation.name");
    static final AttributeKey<String> PROVIDER_NAME = AttributeKey.stringKey("gen_ai.provider.name");
    static final AttributeKey<String> REQUEST_MODEL = AttributeKey.stringKey("gen_ai.request.model");
    static final AttributeKey<Long> REQUEST_MAX_TOKENS = AttributeKey.longKey("gen_ai.request.max_tokens");
    static final AttributeKey<Long> USAGE_INPUT_TOKENS = AttributeKey.longKey("gen_ai.usage.input_tokens");
    static final AttributeKey<Long> USAGE_OUTPUT_TOKENS = AttributeKey.longKey("gen_ai.usage.output_tokens");
    static final AttributeKey<String> AGENT_NAME = AttributeKey.stringKey("gen_ai.agent.name");
    static final AttributeKey<String> CONVERSATION_ID = AttributeKey.stringKey("gen_ai.conversation.id");
    static final AttributeKey<String> TOOL_NAME = AttributeKey.stringKey("gen_ai.tool.name");
    static final AttributeKey<String> TOOL_CALL_ID = AttributeKey.stringKey("gen_ai.tool.call.id");
    static final AttributeKey<String> TOOL_TYPE = AttributeKey.stringKey("gen_ai.tool.type");
    static final AttributeKey<String> ERROR_TYPE = AttributeKey.stringKey("error.type");
    static final AttributeKey<String> SERVER_SERVICE_NAME = AttributeKey.stringKey("server.service.name");

    /** 도메인 속성 (span 한정, 지표 태그 금지). */
    static final AttributeKey<String> AGENT_RUN_ID = AttributeKey.stringKey("aiops.agent_run.id");

    static final String CHAT = "chat";
    static final String EXECUTE_TOOL = "execute_tool";
    static final String INVOKE_AGENT = "invoke_agent";

    /** llm-provider 뒤의 실제 모델 실행 주체 (naming-reference §2.2 well-known 값). */
    static final String PROVIDER_OLLAMA = "ollama";

    /** 지표 태그의 성공 값: 빈 문자열 (Prometheus에서 레이블 부재와 동일, 기존 messaging 지표와 같은 규칙). */
    static final String NO_ERROR = "";

    private GenAiAttributes() {}
}
