---
description: API·이벤트 변경의 계약 선행 설계 (contract-designer 에이전트)
argument-hint: "<변경 요청>"
---

변경 요청: $ARGUMENTS

1. `contract-designer` 에이전트에 위임. 수정 범위는 `contracts/**` 한정
2. 결과 확인: 계약 변경 요약(파일, 변경, 호환성), 서비스별 구현 변경 목록, 열린 질문
3. 계약 확정 뒤 구현 착수. 상태 있는 도메인 추가 시 `domain-modeler` 에이전트 활용
4. 구현 뒤 `make check`, `/review`
