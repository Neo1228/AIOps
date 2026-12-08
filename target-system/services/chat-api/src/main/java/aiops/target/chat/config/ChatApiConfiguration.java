package aiops.target.chat.config;

import aiops.target.chat.conversation.application.ConversationAttachmentService;
import aiops.target.chat.conversation.application.ConversationExportService;
import aiops.target.chat.conversation.application.ConversationForkService;
import aiops.target.chat.conversation.application.ConversationService;
import aiops.target.chat.conversation.domain.AgentId;
import aiops.target.chat.conversation.domain.ConversationAttachmentRepository;
import aiops.target.chat.conversation.domain.ConversationRepository;
import aiops.target.chat.conversation.domain.ConversationSummaryGenerator;
import aiops.target.chat.conversation.domain.ConversationSummaryRepository;
import aiops.target.chat.conversation.domain.MessageRepository;
import aiops.target.chat.conversation.domain.WorkspaceId;
import aiops.target.chat.conversation.infrastructure.HttpAgentOrchestrator;
import aiops.target.chat.conversation.infrastructure.HttpConversationSummaryGenerator;
import aiops.target.chat.openai.application.OpenAiChatService;
import aiops.target.chat.openai.application.OpenAiStreamingService;
import aiops.target.shared.ssm.SsmClients;
import aiops.target.shared.ssm.SsmParameterStore;
import aiops.target.shared.ssm.SsmTimeouts;
import java.time.Clock;
import java.time.Duration;
import java.util.Optional;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Supplier;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.transaction.support.TransactionOperations;
import software.amazon.awssdk.services.ssm.SsmClient;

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

    @Bean
    Clock clock() {
        return Clock.systemUTC();
    }

    @Bean
    HttpAgentOrchestrator agentOrchestrator(ChatApiProperties properties) {
        ChatApiProperties.AgentOrchestrator downstream = properties.downstream().agentOrchestrator();
        Optional<String> parameterValue =
                properties.parameterStore().enabled() ? lookUp(() -> ssmClient(properties)) : Optional.empty();
        Duration readTimeout = SsmTimeouts.resolve(READ_TIMEOUT_PARAMETER, downstream.readTimeout(), parameterValue);
        return new HttpAgentOrchestrator(downstream.baseUrl(), downstream.connectTimeout(), readTimeout);
    }

    @Bean
    @ConditionalOnProperty(prefix = "aiops.target.summary", name = "mode", havingValue = "llm")
    HttpConversationSummaryGenerator conversationSummaryGenerator(ChatApiProperties properties) {
        ChatApiProperties.AgentOrchestrator downstream = properties.downstream().agentOrchestrator();
        return new HttpConversationSummaryGenerator(
                downstream.baseUrl(), downstream.connectTimeout(), downstream.readTimeout());
    }

    @Bean
    OpenAiChatService openAiChatService(HttpAgentOrchestrator agentOrchestrator, ChatApiProperties properties) {
        ChatApiProperties.OpenAiCompatible compatible = properties.openaiCompatible();
        return new OpenAiChatService(
                agentOrchestrator,
                new WorkspaceId(compatible.workspaceId()),
                new AgentId(compatible.agentId()),
                compatible.models());
    }

    @Bean(destroyMethod = "shutdownNow")
    ExecutorService openAiStreamExecutor() {
        return Executors.newFixedThreadPool(
                4, Thread.ofPlatform().name("openai-stream-", 1).daemon(true).factory());
    }

    @Bean
    OpenAiStreamingService openAiStreamingService(OpenAiChatService chatService, ExecutorService openAiStreamExecutor) {
        return new OpenAiStreamingService(chatService, openAiStreamExecutor);
    }

    @Bean
    ConversationExportService conversationExportService(
            aiops.target.chat.conversation.domain.ConversationRepository conversations,
            aiops.target.chat.conversation.domain.MessageRepository messages,
            ConversationSummaryRepository summaries,
            ConversationAttachmentRepository attachments,
            TransactionOperations transactions,
            Clock clock) {
        return new ConversationExportService(conversations, messages, summaries, attachments, transactions, clock);
    }

    @Bean
    ConversationForkService conversationForkService(
            ConversationExportService exportService,
            aiops.target.chat.conversation.domain.MessageRepository messages,
            ConversationSummaryRepository summaries,
            aiops.target.chat.conversation.domain.ConversationForkRepository forks,
            Clock clock) {
        return new ConversationForkService(exportService, messages, summaries, forks, clock);
    }

    @Bean
    ConversationAttachmentService conversationAttachmentService(
            ConversationRepository conversations,
            ConversationAttachmentRepository attachments,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new ConversationAttachmentService(conversations, attachments, transactionOperations, clock);
    }

    @Bean
    ConversationService conversationService(
            ConversationRepository conversations,
            MessageRepository messages,
            ConversationSummaryRepository summaries,
            ConversationAttachmentRepository attachments,
            java.util.Optional<ConversationSummaryGenerator> summaryGenerator,
            HttpAgentOrchestrator agentOrchestrator,
            TransactionOperations transactionOperations,
            Clock clock) {
        return new ConversationService(
                conversations,
                messages,
                summaries,
                attachments,
                summaryGenerator,
                agentOrchestrator,
                transactionOperations,
                clock);
    }

    /** 시작 시 1회 조회 전용 SSM 클라이언트. 조회 후 닫음 (상시 보유 불필요). */
    private static Optional<String> lookUp(Supplier<SsmClient> clients) {
        try (SsmClient ssm = clients.get()) {
            return new SsmParameterStore(ssm).findValue(READ_TIMEOUT_PARAMETER);
        }
    }

    private static SsmClient ssmClient(ChatApiProperties properties) {
        ChatApiProperties.Aws aws = properties.aws();
        return SsmClients.create(
                aws.region(),
                aws.endpointUrl(),
                aws.connectTimeout(),
                properties.parameterStore().callTimeout());
    }
}
