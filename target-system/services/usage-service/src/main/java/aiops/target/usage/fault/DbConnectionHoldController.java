package aiops.target.usage.fault;

import jakarta.validation.Valid;
import java.time.Duration;
import org.springframework.boot.autoconfigure.condition.ConditionalOnBooleanProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;

/**
 * 장애 주입 관리 API {@code db.connection-hold} (로컬 실험 환경 전용, 서비스 계약 밖). 활성 조건: {@link
 * FaultInjectionConfiguration#ENABLED_PROPERTY}.
 *
 * <p>오류 응답: 요청 검증 실패 400 {@code INVALID_REQUEST}, 커넥션 획득 실패 500 {@code INTERNAL_ERROR} (공통 예외 매핑).
 */
@RestController
@RequestMapping("/admin/faults/db-connection-hold")
@ConditionalOnBooleanProperty(FaultInjectionConfiguration.ENABLED_PROPERTY)
public class DbConnectionHoldController {

    private final DbConnectionHold hold;

    public DbConnectionHoldController(DbConnectionHold hold) {
        this.hold = hold;
    }

    @GetMapping
    public DbConnectionHoldResponse getDbConnectionHold() {
        return DbConnectionHoldResponse.from(hold);
    }

    /** 커넥션 점유 시작. 기존 점유는 반환 후 교체. 획득 완료 후 응답. */
    @PutMapping
    public DbConnectionHoldResponse holdDbConnections(@Valid @RequestBody HoldDbConnectionsRequest request) {
        try {
            hold.holdConnections(request.connections(), Duration.ofSeconds(request.ttlSeconds()));
        } catch (IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, e.getMessage(), e);
        }
        return DbConnectionHoldResponse.from(hold);
    }

    /** 점유 해제. 점유 없음이어도 204 (멱등). */
    @DeleteMapping
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void releaseDbConnections() {
        hold.releaseConnections();
    }
}
