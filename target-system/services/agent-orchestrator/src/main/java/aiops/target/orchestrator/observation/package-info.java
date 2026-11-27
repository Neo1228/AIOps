/**
 * GenAI 관측: Agent Run·모델 호출·툴 실행의 span과 지표 (design-conventions §7, naming-reference §2). 업무 클래스의 장식(decorator)·하위
 * 클래스로만 구현, 업무 코드는 관측 API 미의존.
 *
 * <p>HTTP·JDBC span은 OpenTelemetry Java agent 자동 계측 (ADR-0011). 이 패키지는 agent가 만들 수 없는 GenAI span만 담당.
 */
package aiops.target.orchestrator.observation;
