package aiops.target.llmgateway.invocation.infrastructure;

import java.util.Objects;
import java.util.Optional;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import software.amazon.awssdk.core.exception.SdkException;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.model.ParameterNotFoundException;

/** SSM Parameter Store 문자열 파라미터 조회. 조회 실패·부재 시 빈 값 (호출 측 대체값 적용). */
public final class SsmParameterStore {

    private static final Logger log = LoggerFactory.getLogger(SsmParameterStore.class);

    private final SsmClient ssm;

    public SsmParameterStore(SsmClient ssm) {
        this.ssm = Objects.requireNonNull(ssm, "ssm must not be null");
    }

    public Optional<String> findValue(String name) {
        try {
            return Optional.ofNullable(
                    ssm.getParameter(r -> r.name(name)).parameter().value());
        } catch (ParameterNotFoundException e) {
            log.atWarn()
                    .setMessage("ssm parameter not found: {}")
                    .addArgument(name)
                    .addKeyValue("event", "ssm_parameter_not_found")
                    .addKeyValue("parameter", name)
                    .log();
            return Optional.empty();
        } catch (SdkException e) {
            log.atWarn()
                    .setMessage("ssm parameter lookup failed: {} ({})")
                    .addArgument(name)
                    .addArgument(e.toString())
                    .addKeyValue("event", "ssm_parameter_lookup_failed")
                    .addKeyValue("parameter", name)
                    .addKeyValue("exception", e.toString())
                    .log();
            return Optional.empty();
        }
    }
}
