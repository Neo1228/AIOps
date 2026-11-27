package aiops.target.chat.config;

import aiops.target.chat.conversation.application.ConversationService;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.MessageRepository;
import aiops.target.chat.conversation.infrastructure.HttpAgentOrchestrator;
import aiops.target.chat.conversation.infrastructure.SsmParameterStore;
import java.net.URI;
import java.time.Clock;
import java.time.Duration;
import java.util.Optional;
import java.util.function.Supplier;
import java.util.regex.Pattern;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.convert.DurationStyle;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.transaction.support.TransactionOperations;
import software.amazon.awssdk.http.apache5.Apache5HttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.ssm.SsmClient;
import software.amazon.awssdk.services.ssm.SsmClientBuilder;

/**
 * 유스케이스 조립: 저장소 포트 구현(JDBC), agent-orchestrator HTTP 클라이언트, 트랜잭션, 시계.
 *
 * <p>agent-orchestrator read timeout: 시작 시 SSM {@value #READ_TIMEOUT_PARAMETER} 1회 조회, 실패·부재·해석 불가 시
 * {@code aiops.target.downstream.agent-orchestrator.read-timeout} 대체값. 값 변경 반영은 재시작 필요 (ADR-0009, ADR-0006 방식).
 */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(ChatApiProperties.class)
public class ChatApiConfiguration {

    /** agent-orchestrator read timeout SSM 파라미터 이름. */
    public static final String READ_TIMEOUT_PARAMETER = "/aiops/target/chat-api/agent-orchestrator-read-timeout";

    private static final Logger log = LoggerFactory.getLogger(ChatApiConfiguration.class);
    private static final Pattern UNITLESS_NUMBER = Pattern.compile("[-+]?\\d+");

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    HttpAgentOrchestrator agentOrchestrator(ChatApiProperties properties) {
        ChatApiProperties.AgentOrchestrator downstream = properties.downstream().agentOrchestrator();
        Optional<Duration> fromParameterStore = properties.parameterStore().enabled()
                ? lookUp(() -> ssmClient(properties)).flatMap(ChatApiConfiguration::parseTimeout)
                : Optional.empty();
        Duration readTimeout = fromParameterStore.orElse(downstream.readTimeout());
        String source = fromParameterStore.isPresent() ? "ssm" : "application-property";
        log.atInfo()
                .setMessage("agent-orchestrator read timeout applied: {} (source: {})")
                .addArgument(readTimeout)
                .addArgument(source)
                .addKeyValue("event", "downstream_timeout_applied")
                .addKeyValue("server.service.name", "agent-orchestrator")
                .addKeyValue("read_timeout_ms", readTimeout.toMillis())
                .addKeyValue("source", source)
                .log();
        return new HttpAgentOrchestrator(downstream.baseUrl(), downstream.connectTimeout(), readTimeout);
    }

    @Bean
    ConversationService conversationService(
            ConversationRepository conversations,
            MessageRepository messages,
            HttpAgentOrchestrator agentOrchestrator,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new ConversationService(conversations, messages, agentOrchestrator, transactionOperations, clock);
    }

    /** 시작 시 1회 조회 전용 SSM 클라이언트. 조회 후 닫음 (상시 보유 불필요). */
    private static Optional<String> lookUp(Supplier<SsmClient> clients) {
        try (SsmClient ssm = clients.get()) {
            return new SsmParameterStore(ssm).findValue(READ_TIMEOUT_PARAMETER);
        }
    }

    private static SsmClient ssmClient(ChatApiProperties properties) {
        ChatApiProperties.Aws aws = properties.aws();
        Duration callTimeout = properties.parameterStore().callTimeout();
        SsmClientBuilder builder = SsmClient.builder()
                .region(Region.of(aws.region()))
                .httpClientBuilder(Apache5HttpClient.builder()
                        .maxConnections(2)
                        .connectionTimeout(aws.connectTimeout())
                        .socketTimeout(callTimeout))
                .overrideConfiguration(c -> c.apiCallTimeout(callTimeout));
        if (aws.endpointUrl() != null && !aws.endpointUrl().isBlank()) {
            builder.endpointOverride(URI.create(aws.endpointUrl()));
        }
        return builder.build();
    }

    /**
     * SSM 값 해석: 단위 있는 값({@code 25s}, {@code 500ms}), ISO-8601({@code PT25S}). 단위 없는 숫자(ms 해석 위험)·0 이하·해석
     * 불가 값은 빈 값.
     */
    static Optional<Duration> parseTimeout(String value) {
        try {
            String trimmed = value.trim();
            if (UNITLESS_NUMBER.matcher(trimmed).matches()) {
                throw new IllegalArgumentException("timeout must have a unit");
            }
            Duration parsed = DurationStyle.detectAndParse(trimmed);
            if (parsed.isNegative() || parsed.isZero()) {
                throw new IllegalArgumentException("timeout must be positive");
            }
            return Optional.of(parsed);
        } catch (IllegalArgumentException e) {
            log.atWarn()
                    .setMessage("ssm parameter value ignored: {}={}")
                    .addArgument(READ_TIMEOUT_PARAMETER)
                    .addArgument(value)
                    .addKeyValue("event", "ssm_parameter_value_ignored")
                    .addKeyValue("parameter", READ_TIMEOUT_PARAMETER)
                    .addKeyValue("value", value)
                    .log();
            return Optional.empty();
        }
    }
}
