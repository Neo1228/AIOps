package aiops.target.toolruntime.evidence.infrastructure;

import aiops.target.toolruntime.tool.domain.InputProperty;
import aiops.target.toolruntime.tool.domain.InputSchema;
import aiops.target.toolruntime.tool.domain.Tool;
import aiops.target.toolruntime.tool.domain.ToolArguments;
import aiops.target.toolruntime.tool.domain.ToolName;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import tools.jackson.databind.ObjectMapper;

/**
 * {@code infra_metrics} 툴: Prometheus preset query로 PostgreSQL·HikariCP·OTel·Loki·Redis·SQS 적체·컨테이너 자원·알림 상태·서비스 p95의
 * 현재 값을 읽는다. 패널 캡처 이미지와 달리 숫자 근거를 텍스트로 제공한다 (ADR-0065).
 */
public final class InfraMetricsTool implements Tool {

    public static final ToolName NAME = new ToolName("infra_metrics");

    private record Preset(String query, String unit, String description) {}

    private static final Map<String, Preset> PRESETS = Map.ofEntries(
            Map.entry(
                    "http_p95_ms",
                    new Preset(
                            "histogram_quantile(0.95, sum by (le, application) "
                                    + "(rate(http_server_request_duration_seconds_bucket[1h]))) * 1000",
                            "ms",
                            "HTTP p95 by application")),
            Map.entry(
                    "http_5xx_per_second",
                    new Preset(
                            "sum by (application) "
                                    + "(rate(http_server_request_duration_seconds_count"
                                    + "{http_response_status_code=~\"5..\"}[1h]))",
                            "/s",
                            "HTTP 5xx by application")),
            Map.entry(
                    "db_pool_active",
                    new Preset("sum by (pool) (hikaricp_connections_active)", "connections", "HikariCP active")),
            Map.entry(
                    "db_pool_pending",
                    new Preset("sum by (pool) (hikaricp_connections_pending)", "connections", "HikariCP pending")),
            Map.entry(
                    "db_pool_timeouts_1h",
                    new Preset(
                            "sum by (pool) (increase(hikaricp_connections_timeout_total[1h]))",
                            "timeouts",
                            "HikariCP timeouts in 1h")),
            Map.entry(
                    "postgres_connections",
                    new Preset("sum by (datname) (pg_stat_activity_count)", "connections", "PostgreSQL connections")),
            Map.entry(
                    "postgres_size_bytes",
                    new Preset("sum by (datname) (pg_database_size_bytes)", "bytes", "PostgreSQL database size")),
            Map.entry("postgres_locks", new Preset("sum by (datname) (pg_locks_count)", "locks", "PostgreSQL locks")),
            Map.entry("otel_export_queue", new Preset("otelcol_exporter_queue_size", "items", "OTel exporter queue")),
            Map.entry(
                    "loki_dropped_entries_1h",
                    new Preset(
                            "sum(increase(loki_write_dropped_entries_total[1h]))",
                            "entries",
                            "Loki dropped entries 1h")),
            Map.entry("redis_memory_used_bytes", new Preset("redis_memory_used_bytes", "bytes", "Redis used memory")),
            Map.entry(
                    "redis_connected_clients",
                    new Preset("redis_connected_clients", "clients", "Redis connected clients")),
            Map.entry(
                    "redis_evicted_keys_1h",
                    new Preset("increase(redis_evicted_keys_total[1h])", "keys", "Redis evicted keys 1h")),
            Map.entry("targets_up", new Preset("up", "targets", "Prometheus scrape targets")),
            // ADR-0067: SQS 적체(usage-service gauge), 컨테이너 자원(cAdvisor), Alertmanager 알림 상태
            Map.entry(
                    "sqs_queue_messages",
                    new Preset(
                            "max by (messaging_destination_name, state) "
                                    + "(aiops_sqs_queue_messages{state=~\"visible|in_flight\"})",
                            "messages",
                            "SQS queue depth: main queue and DLQ, visible and in_flight")),
            Map.entry(
                    "container_memory_mb",
                    new Preset(
                            "topk(10, max by (name) "
                                    + "(container_memory_working_set_bytes{job=\"cadvisor\",name=~\"aiops-.+\"})) "
                                    + "/ 1048576",
                            "MiB",
                            "Container memory working set, top 10")),
            Map.entry(
                    "container_cpu_percent",
                    new Preset(
                            "topk(10, sum by (name) "
                                    + "(rate(container_cpu_usage_seconds_total"
                                    + "{job=\"cadvisor\",name=~\"aiops-.+\"}[5m]))) * 100",
                            "% of one core",
                            "Container CPU usage over 5m, top 10")),
            Map.entry(
                    "alerts_firing",
                    new Preset(
                            "sum by (alertname) (ALERTS{alertstate=\"firing\"}) or on() vector(0)",
                            "alerts",
                            "Firing Prometheus alerts by alertname (empty labels = none firing)")),
            Map.entry(
                    "alertmanager_alerts_by_state",
                    new Preset(
                            "max by (state) (alertmanager_alerts)",
                            "alerts",
                            "Alertmanager alerts by state (active, suppressed, unprocessed)")),
            Map.entry(
                    "alertmanager_cluster_members",
                    new Preset(
                            "alertmanager_cluster_members", "members", "Alertmanager cluster size seen by each node")));

    private static final InputSchema INPUT_SCHEMA = InputSchema.of(InputProperty.requiredString(
            "preset",
            "Metric preset: http_p95_ms, http_5xx_per_second, db_pool_active, db_pool_pending, "
                    + "db_pool_timeouts_1h, postgres_connections, postgres_size_bytes, postgres_locks, "
                    + "otel_export_queue, loki_dropped_entries_1h, redis_memory_used_bytes, "
                    + "redis_connected_clients, redis_evicted_keys_1h, targets_up, sqs_queue_messages, "
                    + "container_memory_mb, container_cpu_percent, alerts_firing, alertmanager_alerts_by_state, "
                    + "alertmanager_cluster_members",
            3,
            40));

    private final URI baseUrl;
    private final ObjectMapper objectMapper;

    public InfraMetricsTool(URI baseUrl, ObjectMapper objectMapper) {
        this.baseUrl = baseUrl;
        this.objectMapper = objectMapper;
    }

    @Override
    public ToolName name() {
        return NAME;
    }

    @Override
    public String description() {
        return "Reads current infrastructure metric values from Prometheus presets. "
                + "Use for exact PostgreSQL, HikariCP, OTel, Loki, Redis, SQS queue depth, container CPU and memory, "
                + "Alertmanager alert state, or HTTP latency values. "
                + "Quote returned values; do not invent numbers.";
    }

    @Override
    public InputSchema inputSchema() {
        return INPUT_SCHEMA;
    }

    @Override
    public Map<String, Object> execute(ToolArguments arguments) {
        String key = arguments.string("preset");
        Preset preset = PRESETS.get(key);
        if (preset == null) return Map.of("available", false, "reason", "unknown_preset");
        try {
            String encoded = URLEncoder.encode(preset.query(), StandardCharsets.UTF_8);
            HttpURLConnection connection = (HttpURLConnection)
                    baseUrl.resolve("/api/v1/query?query=" + encoded).toURL().openConnection();
            connection.setConnectTimeout(800);
            connection.setReadTimeout(2_000);
            int status = connection.getResponseCode();
            if (status != 200) {
                connection.disconnect();
                return Map.of("available", false, "reason", "prometheus_status_" + status);
            }
            String body;
            try (InputStream input = connection.getInputStream()) {
                body = new String(input.readAllBytes(), StandardCharsets.UTF_8);
            } finally {
                connection.disconnect();
            }
            Map<?, ?> root = objectMapper.readValue(body, Map.class);
            Map<?, ?> data = root.get("data") instanceof Map<?, ?> map ? map : Map.of();
            List<?> result = data.get("result") instanceof List<?> list ? list : List.of();
            List<Map<String, String>> items = new ArrayList<>();
            for (Object item : result) {
                if (!(item instanceof Map<?, ?> row) || !(row.get("metric") instanceof Map<?, ?> labels)) continue;
                if (!(row.get("value") instanceof List<?> value) || value.size() < 2) continue;
                Map<String, String> labelsOut = new LinkedHashMap<>();
                for (String label : new String[] {
                    "application",
                    "pool",
                    "datname",
                    "exporter",
                    "data_type",
                    "http_response_status_code",
                    "job",
                    "messaging_destination_name",
                    "state",
                    "name",
                    "alertname",
                    "instance"
                }) {
                    Object labelValue = labels.get(label);
                    if (labelValue != null && !String.valueOf(labelValue).isBlank()) {
                        labelsOut.put(label, String.valueOf(labelValue));
                    }
                }
                Map<String, String> itemOut = new LinkedHashMap<>();
                itemOut.put("labels", labelsOut.toString());
                itemOut.put("value", format(String.valueOf(value.get(1))) + " " + preset.unit());
                items.add(itemOut);
            }
            return Map.of(
                    "available", true,
                    "preset", key,
                    "query", preset.query(),
                    "unit", preset.unit(),
                    "description", preset.description(),
                    "items", items.stream().limit(20).toList());
        } catch (Exception error) {
            return Map.of("available", false, "reason", "unreachable");
        }
    }

    private static String format(String raw) {
        try {
            double value = Double.parseDouble(raw);
            if (Math.abs(value) >= 100) return String.format(java.util.Locale.ROOT, "%.0f", value);
            if (Math.abs(value) >= 1) return String.format(java.util.Locale.ROOT, "%.2f", value);
            return String.format(java.util.Locale.ROOT, "%.4f", value);
        } catch (NumberFormatException error) {
            return raw;
        }
    }
}
