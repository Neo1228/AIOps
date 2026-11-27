/**
 * 쿼터 예약 담당: 예약·확정·해제·만료, ModelUsageRecorded 이벤트 소비(event_id 기반 멱등 처리).
 *
 * <p>요청 흐름 조율은 범위 밖 (agent-orchestrator 담당).
 */
package aiops.target.usage.reservation;
