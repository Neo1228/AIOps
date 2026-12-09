package aiops.target.usage.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * {@code ModelUsageRecorded} 소비 설정 ({@code aiops.target.usage-events.*}).
 *
 * @param queueName 소비 대상 SQS 큐 이름 (DLQ는 큐 RedrivePolicy로 지정)
 * @param deadLetterQueueName 적체 지표 대상 DLQ 이름 (미지정 시 소비 큐만 조회). 소비 대상이 아님
 * @param consumer 소비자(poller) 설정
 * @param depth 큐 적체 지표 표본 추출 설정 (ADR-0067)
 */
@ConfigurationProperties("aiops.target.usage-events")
public record UsageEventsProperties(String queueName, String deadLetterQueueName, Consumer consumer, Depth depth) {

    /**
     * @param interval 표본 추출 주기 (고정 지연, 첫 실행도 이 값 이후)
     * @param callTimeout SQS 호출 1회 상한. long polling 소비 호출과 별개
     */
    public record Depth(Duration interval, Duration callTimeout) {}

    /**
     * @param enabled 애플리케이션 시작 시 소비 시작 여부. false면 HTTP API만 동작 (테스트용)
     * @param waitTime 수신 1회 long polling 대기 (0~20s). 정지 소요 상한에 포함
     * @param maxMessages 수신 1회 최대 메시지 수 (1~10)
     * @param retryBackoff 수신 실패 후 재시도 대기
     */
    public record Consumer(boolean enabled, Duration waitTime, int maxMessages, Duration retryBackoff) {}
}
