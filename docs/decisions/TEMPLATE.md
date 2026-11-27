---
id: ADR-NNNN
title: 결정 제목
status: proposed   # proposed | accepted | rejected | superseded
tech: []           # 이 ADR의 채택 게이트 기술 키 (tools/guardrails/guardrails.py GATED_TECH). 기각 시 빈 목록
date: YYYY-MM-DD
phase: P0
supersedes:        # 대체 대상 ADR id (해당 시)
---

<!--
작성 규칙
- 파일명: NNNN-kebab-case-title.md (번호 순차 부여)
- proposed: 빈 절 허용. accepted/rejected 전환 시 아래 11개 절 전부 필수 (make lint-guardrails 검사)
- 미해당 절: "해당 없음 — 이유". 빈칸·TBD 금지
- 측정값: 원시 데이터 경로와 재현 명령 병기 (AGENTS.md R3). 미측정 값은 "가정" 표시
- accepted 전환: 사용자 승인 이후에만
- 단계 검토: docs/guides/tech-adoption.md 기술 단계표 기준 (AGENTS.md R13)
-->

## 문제

발생 조건과 문제.

## 기존 방식

기존 처리 방식.

## 측정 근거

한계 확인 데이터 (원시 데이터 경로, 재현 명령).

## 요구사항

개선 대상과 목표 수준.

## 단계 검토

| 항목 | 내용 |
| --- | --- |
| 현재 단계 | 기술 단계표의 현 위치 (예: 비동기 메시징 L2 SQS) |
| 하위·대체 기술과 검토한 대안 | 하위 단계·동급 대체 기술마다 충분 여부를 검토한 target·Incident Intelligence 시나리오 |
| 상향 조건 | 다음 단계로 올리는 측정 지표와 기준값. 단계 건너뛰기 시 건너뛴 단계의 불충분 근거 |

## 기술 후보

대안 목록. "기존 구조 개선"과 "도입하지 않음" 포함.

| 후보 | 장점 | 단점 | 측정 결과 |
| --- | --- | --- | --- |

## 선정 이유

다른 대안 대비 선정 근거.

## 도입 결과

정확도, 시간, 비용, 자원 사용량 변화 (같은 조건의 전후 비교).

## 트레이드오프

추가 복잡도와 운영 부담.

## 남은 한계

현재 방식의 재실패 조건.

## 재현 조건

다른 환경의 같은 실험 수행 조건 (명령, 커밋, 데이터셋, 환경).
