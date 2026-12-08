package aiops.target.chat.config;

import aiops.target.chat.conversation.application.ConversationAttachmentService;
import aiops.target.chat.conversation.application.ConversationExportService;
import aiops.target.chat.conversation.application.ConversationForkService;
import aiops.target.chat.conversation.application.ConversationService;
import aiops.target.chat.conversation.infrastructure.HttpAgentOrchestrator;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationAttachmentRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationForkRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryConversationSummaryRepository;
import aiops.target.chat.conversation.infrastructure.InMemoryMessageRepository;
import aiops.target.chat.conversation.infrastructure.RecordingAgentOrchestratorServer;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneOffset;
import org.springframework.boot.test.context.TestConfiguration;
import org.springframework.context.annotation.Bean;
import org.springframework.transaction.support.TransactionOperations;

/** API slice 테스트용 유스케이스 조립: 메모리 저장소, 프로세스 내 agent-orchestrator 서버, 고정 시계. */
@TestConfiguration(proxyBeanMethods = false)
public class InMemoryApplicationConfiguration {

    public static final Instant NOW = Instant.parse("2026-11-27T10:00:00Z");
    public static final Duration READ_TIMEOUT = Duration.ofMillis(300);

    @Bean
    InMemoryConversationRepository inMemoryConversationRepository() {
        return new InMemoryConversationRepository();
    }

    @Bean
    InMemoryMessageRepository inMemoryMessageRepository() {
        return new InMemoryMessageRepository();
    }

    @Bean(destroyMethod = "close")
    RecordingAgentOrchestratorServer recordingAgentOrchestratorServer() {
        return new RecordingAgentOrchestratorServer();
    }

    @Bean
    InMemoryConversationSummaryRepository inMemoryConversationSummaryRepository() {
        return new InMemoryConversationSummaryRepository();
    }

    @Bean
    ConversationExportService conversationExportService(
            InMemoryConversationRepository conversations,
            InMemoryMessageRepository messages,
            InMemoryConversationSummaryRepository summaries,
            InMemoryConversationAttachmentRepository attachments) {
        return new ConversationExportService(
                conversations,
                messages,
                summaries,
                attachments,
                TransactionOperations.withoutTransaction(),
                Clock.fixed(NOW, ZoneOffset.UTC));
    }

    @Bean
    InMemoryConversationAttachmentRepository inMemoryConversationAttachmentRepository() {
        return new InMemoryConversationAttachmentRepository();
    }

    @Bean
    ConversationAttachmentService conversationAttachmentService(
            InMemoryConversationRepository conversations, InMemoryConversationAttachmentRepository attachments) {
        return new ConversationAttachmentService(
                conversations,
                attachments,
                TransactionOperations.withoutTransaction(),
                Clock.fixed(NOW, ZoneOffset.UTC));
    }

    @Bean
    InMemoryConversationForkRepository inMemoryConversationForkRepository() {
        return new InMemoryConversationForkRepository();
    }

    @Bean
    ConversationForkService conversationForkService(
            ConversationExportService exportService,
            InMemoryMessageRepository messages,
            InMemoryConversationSummaryRepository summaries,
            InMemoryConversationForkRepository forks) {
        return new ConversationForkService(exportService, messages, summaries, forks, Clock.fixed(NOW, ZoneOffset.UTC));
    }

    @Bean
    ConversationService conversationService(
            InMemoryConversationRepository conversations,
            InMemoryMessageRepository messages,
            InMemoryConversationSummaryRepository summaries,
            InMemoryConversationAttachmentRepository attachments,
            RecordingAgentOrchestratorServer server) {
        return new ConversationService(
                conversations,
                messages,
                summaries,
                attachments,
                java.util.Optional.empty(),
                new HttpAgentOrchestrator(server.baseUrl(), Duration.ofSeconds(1), READ_TIMEOUT),
                TransactionOperations.withoutTransaction(),
                Clock.fixed(NOW, ZoneOffset.UTC));
    }
}
