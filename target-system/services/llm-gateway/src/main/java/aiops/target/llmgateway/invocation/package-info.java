/**
 * 모델 호출 담당: 제공자 호출(명시적 timeout, Phase 0 재시도 없음), 토큰 사용량 측정, ModelUsageRecorded 이벤트 발행.
 *
 * <p>쿼터 판단은 범위 밖 (usage-service 담당).
 */
package aiops.target.llmgateway.invocation;
