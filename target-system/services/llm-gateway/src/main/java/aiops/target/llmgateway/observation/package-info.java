/**
 * 관측: SQS 발행 span (design-conventions §7.1). 업무 클래스의 장식(decorator)으로만 구현. HTTP span은 OpenTelemetry Java agent 자동
 * 계측 (ADR-0011).
 */
package aiops.target.llmgateway.observation;
