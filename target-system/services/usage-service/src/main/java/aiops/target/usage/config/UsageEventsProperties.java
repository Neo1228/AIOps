package aiops.target.usage.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;

/**
 * {@code ModelUsageRecorded} 소비 설정 ({@code aiops.target.usage-events.*}).
 *
 * @param queueName 소비 대상 SQS 큐 이름 (DLQ는 큐 RedrivePolicy로 지정)
 * @param consumer 소비자(poller) 설정
 */
@ConfigurationProperties("aiops.target.usage-events")
public record UsageEventsProperties(String queueName, Consumer consumer) {

    /**
     * @param enabled 애플리케이션 시작 시 소비 시작 여부. false면 HTTP API만 동작 (테스트용)
     * @param waitTime 수신 1회 long polling 대기 (0~20s). 정지 소요 상한에 포함
     * @param maxMessages 수신 1회 최대 메시지 수 (1~10)
     * @param retryBackoff 수신 실패 후 재시도 대기
     */
    public record Consumer(boolean enabled, Duration waitTime, int maxMessages, Duration retryBackoff) {}
}
