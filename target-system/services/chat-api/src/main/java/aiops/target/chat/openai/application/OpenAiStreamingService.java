package aiops.target.chat.openai.application;

import aiops.target.chat.conversation.domain.InputMessage;
import java.io.IOException;
import java.time.Instant;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;

/**
 * OpenAI 호환 SSE 응답. Agent Run은 동기 완료 후 본문을 나눠 전송한다.
 *
 * <p>토큰 단위 스트리밍은 아니며, 외부 UI가 요구하는 chunk·[DONE] 형식을 제공한다.
 */
public final class OpenAiStreamingService {

    private static final long TIMEOUT_MILLIS = 120_000L;
    private static final int CHUNK_CHARS = 24;

    private final OpenAiChatService chatService;
    private final ExecutorService executor;

    public OpenAiStreamingService(OpenAiChatService chatService, ExecutorService executor) {
        this.chatService = chatService;
        this.executor = executor;
    }

    public SseEmitter stream(String model, List<InputMessage> messages) {
        SseEmitter emitter = new SseEmitter(TIMEOUT_MILLIS);
        executor.execute(() -> {
            String id = "chatcmpl-" + UUID.randomUUID();
            long created = Instant.now().getEpochSecond();
            try {
                send(emitter, OpenAiStreamChunks.role(id, created, model));
                OpenAiChatService.ChatCompletionResult result = chatService.complete(model, messages);
                String content = result.content();
                for (int index = 0; index < content.length(); index += CHUNK_CHARS) {
                    send(
                            emitter,
                            OpenAiStreamChunks.content(
                                    id,
                                    created,
                                    model,
                                    content.substring(index, Math.min(content.length(), index + CHUNK_CHARS))));
                }
                send(emitter, OpenAiStreamChunks.finish(id, created, model));
                send(emitter, "[DONE]");
                emitter.complete();
            } catch (Exception e) {
                try {
                    send(emitter, OpenAiStreamChunks.error(e.getMessage(), "upstream_error"));
                    send(emitter, "[DONE]");
                } catch (IOException ignored) {
                    // 클라이언트 연결 종료
                }
                emitter.completeWithError(e);
            }
        });
        return emitter;
    }

    private static void send(SseEmitter emitter, Object data) throws IOException {
        emitter.send(SseEmitter.event().data(data));
    }
}
