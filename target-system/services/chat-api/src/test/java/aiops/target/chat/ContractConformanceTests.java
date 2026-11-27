package aiops.target.chat;

import static aiops.target.shared.contracttest.ContractEnumAssertions.assertEnumMatchesContract;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.target.chat.conversation.domain.MessageErrorCode;
import aiops.target.chat.conversation.domain.MessageRole;
import aiops.target.chat.conversation.domain.MessageStatus;
import aiops.target.chat.web.ErrorCode;
import aiops.target.shared.contracttest.ContractSchemas;
import java.util.Arrays;
import org.junit.jupiter.api.Test;

/** 도메인 enum과 contracts/http/common.yaml enum의 일치 검증. */
class ContractConformanceTests {

    @Test
    void messageStatusMatchesContract() {
        assertEnumMatchesContract(MessageStatus.class, "common.yaml", "MessageStatus");
    }

    @Test
    void messageRoleMatchesContract() {
        assertEnumMatchesContract(MessageRole.class, "common.yaml", "MessageRole");
    }

    @Test
    void errorCodesAreDeclaredInContract() {
        assertThat(ContractSchemas.load("common.yaml").enumValues("ErrorCode"))
                .containsAll(Arrays.stream(ErrorCode.values()).map(Enum::name).toList());
    }

    @Test
    void messageErrorCodesAreResponseErrorCodes() {
        assertThat(Arrays.stream(ErrorCode.values()).map(Enum::name).toList())
                .containsAll(
                        Arrays.stream(MessageErrorCode.values()).map(Enum::name).toList());
    }
}
