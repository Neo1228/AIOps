package aiops.target.llmgateway.invocation.infrastructure;

import aiops.target.llmgateway.invocation.domain.ModelUsageEventPublisher;
import aiops.target.llmgateway.invocation.domain.ModelUsageRecorded;
import aiops.target.llmgateway.invocation.domain.Traceparent;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.CopyOnWriteArrayList;

/** 테스트 대역: 발행 이벤트와 traceparent 기록. */
public final class RecordingModelUsageEventPublisher implements ModelUsageEventPublisher {

    /** 발행 하나의 기록. */
    public record Published(ModelUsageRecorded event, Optional<Traceparent> traceparent) {}

    private final List<Published> published = new CopyOnWriteArrayList<>();

    @Override
    public void publish(ModelUsageRecorded event, Optional<Traceparent> traceparent) {
        published.add(new Published(event, traceparent));
    }

    public List<Published> published() {
        return List.copyOf(published);
    }
}
