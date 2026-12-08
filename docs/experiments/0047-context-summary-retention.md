# EXP-0047: 추출 요약 장기 사실 보존

- 날짜: 2026-12-08
- Phase / 작업: 대화 요약 L1 검증 (ADR-0030)
- 대상: chat-api `ConversationService.inputMessages`

## 질문

- 예산 초과로 제거되는 메시지의 사실이 추출 요약에 남는가
- 기존 절단 방식과 보존율 차이는 얼마인가

## 방법

- 오래된 USER 메시지 20건, 각 2,510자
- 각 메시지 시작에 고유 표식 `FACT-00`~`FACT-19` 배치
- 마지막에 사용자 메시지 `final` 추가
- `inputMessages` 결과의 요약 메시지에서 표식 포함 수를 계산
- 기존 절단 기준선: 제거된 메시지의 표식 보존 0건

## 원시 데이터

- `experiments/runs/context-summary-retention.txt`

## 재현 명령

```bash
cd target-system
./gradlew :services:chat-api:test \
  --tests '*ConversationServiceTests.reportsExtractiveSummaryFactRetention' --console=plain
grep -o 'CONTEXT_SUMMARY_RETENTION=[^<]*' \
  services/chat-api/build/test-results/test/TEST-aiops.target.chat.conversation.application.ConversationServiceTests.xml
```

## 결과

| 지표 | 값 |
| --- | --- |
| 제거 메시지 | 9건 |
| 요약에 보존된 표식 | 9건 |
| 보존율 | 100% |
| 기존 절단 보존 | 0건 |

## 해석

- 제거 구간의 시작 표식이 추출 요약에 모두 잔존
- L0 절단 대비 오래된 사실 보존 0 → 9건
- 표식이 메시지 시작일 때 추출 요약에 유리한 조건

## 한계

- 합성 표식·단일 이력. 실제 질문·답변의 의미 보존 미측정
- 표식이 메시지 앞부분이 아닌 경우 보존율 하락 가능
- 요약 품질·환각·토큰 비용 미측정
