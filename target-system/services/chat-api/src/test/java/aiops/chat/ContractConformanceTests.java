package aiops.chat;

import static aiops.contracttesting.ContractEnumAssertions.assertEnumMatchesContract;
import static org.assertj.core.api.Assertions.assertThat;

import aiops.chat.conversation.domain.MessageErrorCode;
import aiops.chat.conversation.domain.MessageRole;
import aiops.chat.conversation.domain.MessageStatus;
import aiops.chat.support.ErrorCode;
import aiops.contracttesting.ContractSchemas;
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
