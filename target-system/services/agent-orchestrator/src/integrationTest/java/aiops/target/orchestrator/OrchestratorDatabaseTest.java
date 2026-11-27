package aiops.target.orchestrator;

import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment;

/**
 * Compose PostgreSQL(orchestrator DB, localhost:5432) 대상 통합 테스트 공통 설정. 모든 테스트가 같은 Spring 컨텍스트 공유.
 *
 * <p>DB 미기동 시 컨텍스트 기동 실패 → 테스트 실패 (건너뛰기 없음). SSM 조회 비활성화. 선행: {@code make up}.
 */
@Target(ElementType.TYPE)
@Retention(RetentionPolicy.RUNTIME)
@SpringBootTest(
        webEnvironment = WebEnvironment.NONE,
        properties = {
            "spring.datasource.hikari.connection-timeout=3000",
            "aiops.target.parameter-store.enabled=false",
            "aiops.target.aws.endpoint-url=http://127.0.0.1:9"
        })
public @interface OrchestratorDatabaseTest {}
