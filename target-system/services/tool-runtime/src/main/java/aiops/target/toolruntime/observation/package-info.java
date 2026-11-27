/**
 * 관측: 툴 실행 span {@code execute_tool {tool_name}}과 지표 {@code gen_ai.execute_tool.duration} (design-conventions §7). 툴 구현의
 * 장식(decorator)으로만 구현. HTTP span은 OpenTelemetry Java agent 자동 계측 (ADR-0011).
 */
package aiops.target.toolruntime.observation;
