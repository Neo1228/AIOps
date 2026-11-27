---
description: 분석 코드(intelligence/)의 정답 데이터(evaluation/) 접근 감지 (AGENTS.md R4)
condition: "(?i)ground[\\s_.-]?truth|\\bevaluation\\x2f|\\bevaluation\\\\|\\bfrom\\s+evaluation\\b|\\bimport\\s+evaluation\\b"
scope: "tool:edit(intelligence/**), tool:write(intelligence/**)"
interruptMode: tool-only
repeatMode: always
---

정답 데이터 접근 감지 (AGENTS.md R4).

- `intelligence/` 코드의 `evaluation/` import·경로 참조·파일 읽기 금지
- 분석 입력은 텔레메트리(지표, 로그, 트레이스, 변경 이벤트)만
- 평가 연결은 `experiments/` 실행기 책임. 분석 결과와 정답 비교도 실행기 쪽
