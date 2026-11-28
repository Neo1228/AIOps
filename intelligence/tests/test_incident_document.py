from datetime import timedelta

from factories import T0, make_event

from incident_intelligence.correlation.domain.incident_document import incident_document, service_token


def test_incident_document_keeps_warn_error_log_lines_within_margin_with_service_token():
    events = [
        make_event(
            message="pool wait 3000 ms", service="usage-service", observed_at=T0 - timedelta(milliseconds=900)
        ),
        make_event(message="outcome unknown", level="INFO", observed_at=T0),
        make_event(message="http_response status=504", service="load-generator", level=None, observed_at=T0),
        make_event(
            message="read timeout",
            service="llm-gateway",
            level="ERROR",
            observed_at=T0 + timedelta(seconds=5),
        ),
        make_event(message="too early", observed_at=T0 - timedelta(seconds=2)),
    ]

    document = incident_document(events, T0, T0 + timedelta(seconds=4))

    assert document == "svc_usage_service pool wait <num> ms\nsvc_llm_gateway read timeout"


def test_service_token_replaces_non_word_characters():
    assert service_token("agent-orchestrator") == "svc_agent_orchestrator"
