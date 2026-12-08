package aiops.target.chat.config;

import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import java.time.Clock;
import java.time.Duration;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

/** 오래된 대화 요약 정리. 요약은 대화 맥락 보조 자료이므로 TTL 초과 시 삭제한다. */
@Component
public class ConversationSummaryCleanup {

    private static final Logger log = LoggerFactory.getLogger(ConversationSummaryCleanup.class);

    private final ConversationSummaryRepository summaries;
    private final Clock clock;
    private final Duration ttl;

    public ConversationSummaryCleanup(
            ConversationSummaryRepository summaries,
            Clock clock,
            @Value("${aiops.target.summary.ttl:90d}") Duration ttl) {
        this.summaries = summaries;
        this.clock = clock;
        this.ttl = ttl;
    }

    @Scheduled(fixedDelayString = "${aiops.target.summary.cleanup-interval:1h}")
    public void cleanup() {
        int deleted = summaries.deleteUpdatedBefore(clock.instant().minus(ttl));
        if (deleted > 0) {
            log.info("conversation summaries deleted count={} ttl={}", deleted, ttl);
        }
    }
}
