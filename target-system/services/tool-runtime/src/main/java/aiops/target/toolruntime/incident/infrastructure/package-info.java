/**
 * Incident Intelligence 조회 툴 어댑터 ({@code incident_list}, {@code incident_detail}, {@code automation_kpi}).
 * 분석 DB를 직접 읽지 않고 읽기 전용 HTTP API({@code contracts/http/intelligence-api.openapi.yaml})만 호출한다.
 */
package aiops.target.toolruntime.incident.infrastructure;
