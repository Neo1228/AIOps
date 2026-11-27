package aiops.target.llmgateway.invocation.domain;

import java.util.List;
import java.util.Objects;

/**
 * 제공자에 보내는 모델 입력.
 *
 * @param model 요청 모델 별칭
 * @param messages 입력 메시지. 1개 이상
 * @param tools 모델에 제공할 툴. 없으면 빈 목록
 * @param maxOutputTokens 최대 출력 토큰. 1 이상, 제한 없으면 null
 */
public record ModelPrompt(
        ModelAlias model, List<ModelMessage> messages, List<ModelTool> tools, Integer maxOutputTokens) {

    public ModelPrompt {
        Objects.requireNonNull(model, "model must not be null");
        Objects.requireNonNull(messages, "messages must not be null");
        if (messages.isEmpty()) {
            throw new IllegalArgumentException("messages must not be empty");
        }
        if (maxOutputTokens != null && maxOutputTokens < 1) {
            throw new IllegalArgumentException("maxOutputTokens must be >= 1");
        }
        messages = List.copyOf(messages);
        tools = tools == null ? List.of() : List.copyOf(tools);
    }
}
