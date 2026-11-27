package aiops.target.shared.web;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class StandardHeadersTests {

    @Test
    void usesWireNamesFromDesignConventions() {
        assertThat(StandardHeaders.TRACEPARENT).isEqualTo("traceparent");
        assertThat(StandardHeaders.BAGGAGE).isEqualTo("baggage");
        assertThat(StandardHeaders.IDEMPOTENCY_KEY).isEqualTo("Idempotency-Key");
        assertThat(StandardHeaders.REQUEST_ID).isEqualTo("X-Request-Id");
    }
}
