/**
 * 서비스 간 공통 기술 요소: 오류 응답 형식(RFC 9457 Problem Details), 미디어 타입, 오류 분류, 표준 헤더 이름, 상태 전이 예외.
 *
 * <p>도메인 타입(AgentRun, TokenCount 등) 배치 금지. 서비스 간 도메인 모델 공유는 분산 모놀리스의 원인.
 */
package aiops.target.shared.web;
