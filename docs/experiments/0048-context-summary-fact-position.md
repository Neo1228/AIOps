# EXP-0048: 요약 문장 선택의 위치별 사실 보존

- 날짜: 2026-12-08
- Phase / 작업: 대화 요약 L1 보강 (ADR-0030)
- 대상: chat-api `ConversationSummary` 문장 선택

## 질문

- 메시지 끝에 있는 사실도 추출 요약에 남는가
- 고정 앞부분 절단과 보존율 차이는 얼마인가

## 방법

- 오래된 USER 메시지 20건, 각 2,507자
- 각 메시지: 앞 1,000자 → 중간 1,400자 → 끝에 고유 표식 `FACT-00.`~`FACT-19.`
- 마지막에 사용자 메시지 `final`
- `inputMessages` 결과 요약에서 표식 포함 수 계산
- 비교: 각 원문 앞 160자(기존 절단)의 표식 포함 수

## 원시 데이터

- `experiments/runs/context-summary-fact-position-retention.txt`

## 재현 명령

```bash
cd target-system
./gradlew :services:chat-api:test \
  --tests '*ConversationServiceTests.reportsFactRetentionForFactsAtMessageEnd' --console=plain
grep -o 'CONTEXT_SUMMARY_FACT_END_RETENTION=[^<]*' \
  services/chat-api/build/test-results/test/TEST-aiops.target.chat.conversation.application.ConversationServiceTests.xml
```

## 결과

| 지표 | 값 |
| --- | --- |
| 제거 메시지 | 8건 |
| 문장 선택 요약 보존 | 8건 |
| 보존율 | 100% |
| 기존 앞부분 절단 보존 | 0건 |

## 해석

- 첫 문장·마지막 문장·숫자 문장을 우선 선택해 메시지 끝 사실을 보존
- 기존 고정 앞부분 절단 대비 끝 사실 보존 0 → 8건
- 앞부분 사실 보존 시험(EXP-0047)은 9/9 유지

## 한계

- 합성 문장·단일 이력. 실제 대화의 의미 보존 미측정
- 문장 구분이 없는 단일 문장 메시지는 앞부분 절단으로 퇴화
- 요약 품질·환각·토큰 비용 미측정
