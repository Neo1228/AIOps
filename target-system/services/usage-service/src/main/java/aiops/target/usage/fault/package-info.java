/**
 * 장애 주입 (로컬 실험 환경 전용, 운영 경로와 분리). 메커니즘 이름 기준 (AGENTS.md R4), 모든 주입에 TTL 필수 (R6).
 *
 * <p>기본 비활성: {@code aiops.target.usage-service.fault-injection.enabled=true}일 때만 빈·관리 API 등록. 주입 상태·요청은 로그·지표·span에
 * 미기록 (관측 데이터의 주입 흔적 방지).
 */
package aiops.target.usage.fault;
