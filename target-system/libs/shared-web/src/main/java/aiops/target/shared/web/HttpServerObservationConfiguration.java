package aiops.target.shared.web;

import org.springframework.boot.autoconfigure.AutoConfiguration;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.context.annotation.Bean;
import org.springframework.http.server.observation.OpenTelemetryServerRequestObservationConvention;
import org.springframework.http.server.observation.ServerRequestObservationConvention;

/**
 * HTTP 서버 지표 이름·태그를 OpenTelemetry semantic conventions로 통일: {@code http.server.request.duration}, 태그
 * {@code http.request.method}·{@code http.route}·{@code http.response.status_code}·{@code error.type}
 * (design-conventions §7.3). Spring 기본값({@code http.server.requests}) 대체.
 *
 * <p>span은 OpenTelemetry Java agent가 생성 (ADR-0011). 이 관측은 지표 전용.
 */
@AutoConfiguration
public class HttpServerObservationConfiguration {

    @Bean
    @ConditionalOnMissingBean(ServerRequestObservationConvention.class)
    ServerRequestObservationConvention serverRequestObservationConvention() {
        return new OpenTelemetryServerRequestObservationConvention();
    }
}
