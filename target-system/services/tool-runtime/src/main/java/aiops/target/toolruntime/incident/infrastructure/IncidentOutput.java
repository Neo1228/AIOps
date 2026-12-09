package aiops.target.toolruntime.incident.infrastructure;

import aiops.target.toolruntime.tool.domain.InvalidToolInputException;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.regex.Pattern;

/** API의 Incident 요약을 에이전트용 compact 맵으로 바꾼다. 긴 trace_explore_url은 traceLink=true(상세)일 때만 포함해 목록 출력 크기를 줄인다. 값은 API 응답 그대로 옮기고 계산·추정은 링크 생성뿐. */
final class IncidentOutput {

    static final String OPERATIONAL_SCHEMA = "public";
    static final Pattern SCHEMA_NAME = Pattern.compile("^[a-z][a-z0-9_]{0,62}$");
    private static final ZoneId SEOUL = ZoneId.of("Asia/Seoul");

    private IncidentOutput() {}

    static String scope(String schema) {
        return OPERATIONAL_SCHEMA.equals(schema) ? "operational" : "experiment_sample";
    }

    /** days=0은 범위 기본값: 운영은 operationalDays, 실험 표본은 전체 기록(3650일). */
    static long windowDays(Long requested, String schema, long operationalDays) {
        if (requested != null && requested > 0) return requested;
        return OPERATIONAL_SCHEMA.equals(schema) ? operationalDays : 3650L;
    }

    static String seoul(String instant) {
        if (instant == null) return null;
        return ZonedDateTime.ofInstant(Instant.parse(instant), SEOUL)
                .toOffsetDateTime()
                .toString();
    }

    static Map<String, Object> summary(Map<?, ?> incident, GrafanaLinks links, boolean traceLink) {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("incident_id", ApiFields.text(incident, "incident_id"));
        out.put("detected_at", ApiFields.text(incident, "detected_at"));
        out.put("detected_at_kst", seoul(ApiFields.text(incident, "detected_at")));
        out.put("outcome", ApiFields.text(incident, "outcome"));
        putIfPresent(out, "root_cause", ApiFields.text(incident, "root_cause"));
        putIfPresent(out, "root_service", ApiFields.text(incident, "root_service"));
        out.put("alert_count", ApiFields.number(incident, "alert_count"));
        Map<?, ?> triage = ApiFields.map(incident, "triage");
        if (!triage.isEmpty()) {
            out.put("triage", ApiFields.text(triage, "action") + " (" + ApiFields.text(triage, "reason") + ")");
        }
        Map<?, ?> remediation = ApiFields.map(incident, "remediation");
        if (!remediation.isEmpty()) {
            Map<String, Object> rem = new LinkedHashMap<>();
            putIfPresent(rem, "runbook", ApiFields.text(remediation, "runbook"));
            rem.put("level", ApiFields.number(remediation, "level"));
            rem.put("state", ApiFields.text(remediation, "state"));
            putIfPresent(rem, "confidence", ApiFields.text(remediation, "confidence"));
            putIfPresent(rem, "novelty", ApiFields.text(remediation, "novelty"));
            putIfPresent(rem, "reason", ApiFields.text(remediation, "reason"));
            putIfPresent(rem, "finished_at", ApiFields.text(remediation, "finished_at"));
            out.put("remediation", rem);
        }
        out.put("human_interventions", ApiFields.number(incident, "human_interventions"));
        out.put("rollbacks", ApiFields.number(incident, "rollbacks"));
        putIfPresent(out, "correlated_to", ApiFields.text(incident, "correlated_to"));
        String traceId = ApiFields.text(incident, "trace_id");
        Map<?, ?> window = ApiFields.map(incident, "evidence_window");
        if (!window.isEmpty()) {
            String from = ApiFields.text(window, "from");
            String to = ApiFields.text(window, "to");
            out.put("evidence_window", Map.of("from", from, "to", to));
            out.put("dashboard_url", links.dashboardUrl(from, to));
            if (traceId != null) {
                out.put("trace_id", traceId);
                if (traceLink) out.put("trace_explore_url", links.traceExploreUrl(traceId, from, to));
                out.put(
                        "capture_evidence_args",
                        "trace_id=" + traceId + ", from=" + from + ", to=" + to + ", dashboard_uid="
                                + GrafanaLinks.DASHBOARD_UID);
            }
        } else if (traceId != null) {
            out.put("trace_id", traceId);
        }
        return out;
    }

    /** 선택 스키마 입력 검증. 비어 있으면 운영 범위. 형식 위반은 입력 오류. */
    static String schemaOrOperational(String schema) {
        if (schema == null || schema.isBlank()) return OPERATIONAL_SCHEMA;
        if (!SCHEMA_NAME.matcher(schema).matches()) {
            throw new InvalidToolInputException("arguments.schema: must match " + SCHEMA_NAME.pattern());
        }
        return schema;
    }

    /** 200이 아닌 응답을 에이전트가 근거 부족으로 전달할 수 있는 사유로 변환. */
    static Map<String, Object> unavailable(IntelligenceApiClient.Response response, String notFoundReason) {
        String reason;
        if (response.status() == 404) {
            String detail = ApiFields.text(response.body(), "detail");
            reason = detail != null && detail.startsWith("unknown schema") ? "unknown_schema" : notFoundReason;
        } else if (response.status() == 401) {
            reason = "intelligence_unauthorized";
        } else if (response.status() == 503) {
            reason = "analysis_database_unavailable";
        } else {
            reason = "intelligence_status_" + response.status();
        }
        return Map.of("available", false, "reason", reason);
    }

    private static void putIfPresent(Map<String, Object> out, String key, String value) {
        if (value != null && !value.isBlank()) out.put(key, value);
    }
}
