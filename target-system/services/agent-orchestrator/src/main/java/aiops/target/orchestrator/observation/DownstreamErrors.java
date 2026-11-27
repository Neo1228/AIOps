package aiops.target.orchestrator.observation;

import aiops.target.orchestrator.run.domain.DownstreamFailedException;
import aiops.target.orchestrator.run.domain.DownstreamRejectedException;

/** 하위 호출 예외 → {@code error.type} 값 (오류 코드, design-conventions §7.2). */
final class DownstreamErrors {

    private DownstreamErrors() {}

    static String errorType(RuntimeException e) {
        return switch (e) {
            case DownstreamFailedException failed -> failed.toErrorDetail().code();
            case DownstreamRejectedException rejected -> rejected.code();
            default -> e.getClass().getName();
        };
    }
}
