package aiops.target.toolruntime.tool.domain;

import aiops.target.shared.kernel.ToolName;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * 호출 횟수·인터럽트 여부를 기록하는 툴 (테스트 대역). 동작: 고정 결과 반환, 지연 후 반환, 예외 발생 중 하나.
 */
public final class RecordingTool implements Tool {

    private final ToolName name;
    private final Map<String, Object> output;
    private final Duration delay;
    private final RuntimeException failure;
    private final AtomicInteger calls = new AtomicInteger();
    private final CountDownLatch started = new CountDownLatch(1);
    private final CountDownLatch interrupted = new CountDownLatch(1);

    private RecordingTool(String name, Map<String, Object> output, Duration delay, RuntimeException failure) {
        this.name = new ToolName(name);
        this.output = output;
        this.delay = delay;
        this.failure = failure;
    }

    public static RecordingTool returning(String name, Map<String, Object> output) {
        return new RecordingTool(name, output, Duration.ZERO, null);
    }

    public static RecordingTool delayed(String name, Duration delay) {
        return new RecordingTool(name, Map.of("delayed", true), delay, null);
    }

    public static RecordingTool failing(String name, RuntimeException failure) {
        return new RecordingTool(name, Map.of(), Duration.ZERO, failure);
    }

    @Override
    public ToolName name() {
        return name;
    }

    @Override
    public String description() {
        return "test tool " + name;
    }

    @Override
    public InputSchema inputSchema() {
        return InputSchema.of(InputProperty.optionalString("note", "free text", 0, 16, null));
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        calls.incrementAndGet();
        started.countDown();
        if (failure != null) {
            throw failure;
        }
        if (!delay.isZero()) {
            try {
                Thread.sleep(delay);
            } catch (InterruptedException e) {
                interrupted.countDown();
                Thread.currentThread().interrupt();
                throw new IllegalStateException("interrupted", e);
            }
        }
        return output;
    }

    public int calls() {
        return calls.get();
    }

    /** 실행 시작까지 대기. */
    public boolean awaitStarted(Duration timeout) throws InterruptedException {
        return started.await(timeout.toMillis(), TimeUnit.MILLISECONDS);
    }

    /** 실행 스레드 인터럽트까지 대기. */
    public boolean awaitInterrupted(Duration timeout) throws InterruptedException {
        return interrupted.await(timeout.toMillis(), TimeUnit.MILLISECONDS);
    }
}
