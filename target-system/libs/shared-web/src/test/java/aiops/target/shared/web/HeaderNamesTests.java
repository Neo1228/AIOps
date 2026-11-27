package aiops.target.shared.web;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class HeaderNamesTests {

    @Test
    void usesWireNamesFromDesignConventions() {
        assertThat(HeaderNames.TRACEPARENT).isEqualTo("traceparent");
        assertThat(HeaderNames.BAGGAGE).isEqualTo("baggage");
        assertThat(HeaderNames.IDEMPOTENCY_KEY).isEqualTo("Idempotency-Key");
        assertThat(HeaderNames.REQUEST_ID).isEqualTo("X-Request-Id");
    }
}
