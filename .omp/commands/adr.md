---
description: 기술 도입·미도입 결정용 ADR 초안 작성 (status proposed)
argument-hint: "<주제>"
---

주제: $ARGUMENTS

1. `docs/guides/tech-adoption.md`, `docs/decisions/TEMPLATE.md` 확인
2. `docs/decisions/`의 다음 번호로 `NNNN-kebab-case-title.md` 생성
3. `status: proposed`로 작성. 현재 확인 가능한 절(문제, 기존 방식, 단계 검토, 기술 후보)만 작성
   - 단계 검토: 기술 단계표의 현재 단계, 하위·대체 기술과 가정 시나리오, 상향 조건 (R13)
   - 측정 근거가 없으면 수치 대신 "측정 필요: <실험>" 표기 (R3)
   - 후보에 "기존 구조 개선"과 "도입하지 않음" 포함
4. `accepted` 전환과 의존성 추가 금지. 측정 완료와 사용자 승인 뒤의 일
5. 문체: korean-noun-style(명사 종결 개조식)
6. `make lint-guardrails`, `make lint-docs`로 형식 확인
