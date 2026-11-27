package aiops.target.usage.fault;

import static org.assertj.core.api.Assertions.assertThat;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import aiops.target.usage.config.InMemoryApplicationConfiguration;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.context.ApplicationContext;
import org.springframework.context.annotation.Import;
import org.springframework.test.web.servlet.MockMvc;

/** 기본 설정(장애 주입 비활성): 관리 API·점유 빈 미등록. */
@WebMvcTest
@Import(InMemoryApplicationConfiguration.class)
class FaultInjectionDisabledTests {

    @Autowired
    MockMvc mockMvc;

    @Autowired
    ApplicationContext context;

    @Test
    void adminApiIsAbsentByDefault() throws Exception {
        mockMvc.perform(get("/admin/faults/db-connection-hold")).andExpect(status().isNotFound());

        assertThat(context.getBeanNamesForType(DbConnectionHoldController.class))
                .isEmpty();
        assertThat(context.getBeanNamesForType(DbConnectionHold.class)).isEmpty();
    }
}
