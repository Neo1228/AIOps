package aiops.target.usage;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;
import org.springframework.boot.micrometer.metrics.test.autoconfigure.AutoConfigureMetrics;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;

/**
 * Compose PostgreSQL(usage DB, localhost:5432) 대상 통합 테스트 공통 설정. 모든 테스트가 같은 Spring 컨텍스트 공유.
 *
 * <p>사용량 이벤트 소비 비활성화: 실제 큐 {@code model-usage-events} 미소비 (SQS 통합 테스트는 전용 큐 생성). 만료 정리 주기 1h: 공유 컨텍스트
 * 수명 안에서 스케줄 실행 없음 (만료 정리는 테스트가 직접 호출). SSM 주기 조회 비활성화: 실제 파라미터 값이 테스트 풀 크기를
 * 바꾸지 않도록 (풀 크기 변경 테스트는 전용 파라미터 사용).
 *
 * <p>DB 미기동 시 컨텍스트 기동 실패 → 테스트 실패 (건너뛰기 없음, ADR-0004). 선행: {@code make up}.
 */
@Target(ElementType.TYPE)
@Retention(RetentionPolicy.RUNTIME)
@SpringBootTest(
        webEnvironment = WebEnvironment.RANDOM_PORT,
        properties = {
            "spring.datasource.hikari.connection-timeout=3000",
            "aiops.target.usage-events.consumer.enabled=false",
            "aiops.target.parameter-store.enabled=false",
            "aiops.target.usage-service.expiry-sweep.interval=1h"
        })
@AutoConfigureMetrics
public @interface UsageDatabaseTest {}
