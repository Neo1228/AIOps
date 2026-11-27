package aiops.target.shared.kernel;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

class IllegalStatusTransitionExceptionTests {

    private enum SampleStatus {
        OPENED,
        CLOSED
    }

    @Test
    void describesEntityIdAndTransition() {
        var exception = new IllegalStatusTransitionException("Sample", "42", SampleStatus.CLOSED, SampleStatus.OPENED);

        assertThat(exception).hasMessage("Sample 42: status transition CLOSED -> OPENED is not allowed");
        assertThat(exception.entity()).isEqualTo("Sample");
        assertThat(exception.entityId()).contains("42");
        assertThat(exception.from()).isEqualTo(SampleStatus.CLOSED);
        assertThat(exception.to()).isEqualTo(SampleStatus.OPENED);
    }

    @Test
    void omitsEntityIdWhenUnknown() {
        var exception = new IllegalStatusTransitionException("Sample", SampleStatus.CLOSED, SampleStatus.OPENED);

        assertThat(exception).hasMessage("Sample: status transition CLOSED -> OPENED is not allowed");
        assertThat(exception.entityId()).isEmpty();
    }
}
