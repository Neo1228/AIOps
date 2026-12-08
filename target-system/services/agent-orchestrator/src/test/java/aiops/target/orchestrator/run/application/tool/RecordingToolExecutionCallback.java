package aiops.target.orchestrator.run.application.tool;

import aiops.target.orchestrator.run.domain.ToolCall;
import java.util.ArrayList;
import java.util.List;

/** 콜백 호출 순서·내용 기록. 테스트 전용, 스레드 안전하지 않다. */
public final class RecordingToolExecutionCallback implements ToolExecutionCallback {

    public record Event(String phase, ToolCall call, String stepId, Boolean ok, String detail) {}

    private final List<Event> events = new ArrayList<>();

    @Override
    public void onStart(ToolCall call, String stepId) {
        events.add(new Event("start", call, stepId, null, null));
    }

    @Override
    public void onResult(ToolCall call, String stepId, boolean ok, String detail) {
        events.add(new Event("result", call, stepId, ok, detail));
    }

    public List<Event> events() {
        return List.copyOf(events);
    }
}
